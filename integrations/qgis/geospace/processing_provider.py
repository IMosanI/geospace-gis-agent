"""Native QGIS modeler nodes using a pinned, human-reviewed GeoSpace saved model."""
import json
from pathlib import Path
import tempfile

from qgis.core import (
    QgsFeatureSink, QgsProcessingAlgorithm, QgsProcessingException,
    QgsProcessingOutputString, QgsProcessingParameterBoolean, QgsProcessingParameterFeatureSink,
    QgsProcessingParameterNumber, QgsProcessingParameterRasterDestination,
    QgsProcessingParameterString, QgsProcessingProvider, QgsVectorFileWriter, QgsVectorLayer,
)
from .geospace_desktop import Client, DesktopError


class SavedModelAlgorithm(QgsProcessingAlgorithm):
    """No host-owned QObjects or project edits in this Processing worker."""
    def group(self): return '已保存的 GeoSpace 模型'
    def groupId(self): return 'saved_models'

    def common(self):
        self.addParameter(QgsProcessingParameterString('ENDPOINT', '本机 GeoSpace 服务', 'http://127.0.0.1:18780'))
        self.addParameter(QgsProcessingParameterString('PROJECT_ID', 'GeoSpace 工程 ID'))
        self.addParameter(QgsProcessingParameterString('MODEL_ID', '已保存模型 ID'))
        self.addParameter(QgsProcessingParameterNumber('REVISION', '已审查模型版本',
                          type=QgsProcessingParameterNumber.Integer, defaultValue=1, minValue=1))

    def connection(self, p, ctx):
        return (Client(self.parameterAsString(p, 'ENDPOINT', ctx).strip()),
                self.parameterAsString(p, 'PROJECT_ID', ctx).strip(),
                self.parameterAsString(p, 'MODEL_ID', ctx).strip(),
                self.parameterAsInt(p, 'REVISION', ctx))


class ReviewSavedModel(SavedModelAlgorithm):
    def name(self): return 'review_saved_model'
    def displayName(self): return '1. 审查模型版本与输入快照'
    def createInstance(self): return ReviewSavedModel()
    def shortHelpString(self):
        return '仅读取指定已保存模型。检查工作台中的图、参数及输入后，将输入绑定 JSON 复制给运行工具。不创建 GIS 任务。'
    def initAlgorithm(self, config=None):
        self.common()
        self.addOutput(QgsProcessingOutputString('INPUT_BINDINGS', '当前输入绑定 JSON（仅在人工审查后使用）'))
        self.addOutput(QgsProcessingOutputString('OUTPUT_NODES', '可选输出节点 ID'))
    def processAlgorithm(self, p, ctx, feedback):
        try:
            client, pid, mid, revision = self.connection(p, ctx)
            model = client.model(pid, mid)
            if model['revision'] != revision:
                raise DesktopError('模型版本已变化，请重新审查')
            bindings = client.model_input_bindings(pid, mid, revision)
            encoded = json.dumps(bindings, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
            outputs = [n['id'] for n in model['graph']['nodes'] if n['kind'] == 'output']
            feedback.pushInfo('模型：' + model['graph']['name'] + '；输出节点：' + ', '.join(outputs))
            feedback.pushInfo('审查地址：' + client.link(pid, 'model'))
            feedback.pushInfo('输入绑定 JSON：' + encoded)
            return {'INPUT_BINDINGS': encoded, 'OUTPUT_NODES': json.dumps(outputs, ensure_ascii=False)}
        except (DesktopError, ValueError, KeyError, OSError) as exc:
            raise QgsProcessingException(str(exc)) from exc


class RunSavedModel(SavedModelAlgorithm):
    def __init__(self, kind):
        super().__init__()
        self.kind = kind
    def name(self): return 'run_saved_' + self.kind + '_model'
    def displayName(self):
        return '2. 运行已审查模型 → ' + ('矢量图层' if self.kind == 'vector' else 'GeoTIFF 栅格')
    def createInstance(self): return RunSavedModel(self.kind)
    def shortHelpString(self):
        return ('明确审查固定版本、输入和指定输出节点后执行。模型仍使用 GeoSpace 工程内的固定输入，'
                '不是执行任意脚本或转换原生模型。需本机服务；取消会请求停止本次运行。'
                '仅导出成功任务的空间成果，提供可接入 QGIS 模型设计器的类型化输出。')
    def initAlgorithm(self, config=None):
        self.common()
        self.addParameter(QgsProcessingParameterString('INPUT_BINDINGS', '从审查工具复制的输入绑定 JSON', multiLine=True))
        self.addParameter(QgsProcessingParameterString('OUTPUT_NODE', '模型输出节点 ID（不是图层名）'))
        self.addParameter(QgsProcessingParameterBoolean('REVIEWED', '已在工作台审查模型、参数和输入版本', False))
        output_class = QgsProcessingParameterFeatureSink if self.kind == 'vector' else QgsProcessingParameterRasterDestination
        self.addParameter(output_class('OUTPUT', '成果副本（选择新输出；栅格限 .tif/.tiff）'))
        self.addOutput(QgsProcessingOutputString('RUN_ID', 'GeoSpace 运行 ID'))
    def processAlgorithm(self, p, ctx, feedback):
        try:
            if not self.parameterAsBool(p, 'REVIEWED', ctx):
                raise DesktopError('必须先审查模型和输入并明确确认')
            client, pid, mid, rev = self.connection(p, ctx)
            receipt = json.loads(self.parameterAsString(p, 'INPUT_BINDINGS', ctx))
            if not isinstance(receipt, dict):
                raise DesktopError('输入绑定应为审查工具给出的 JSON 对象')
            output_id = self.parameterAsString(p, 'OUTPUT_NODE', ctx).strip()
            model = client.model(pid, mid)
            if model['revision'] != rev or output_id not in {
                    node['id'] for node in model['graph']['nodes'] if node['kind'] == 'output'}:
                raise DesktopError('模型版本或指定输出节点已变化，请重新审查')
            # Identify the supplying tool before launching anything. Uncertain/unsupported
            # outputs are not allowed to silently run a wrong typed modeler node.
            graph = model['graph']
            parents = [e['source'] for e in graph['edges'] if e['target'] == output_id and e['target_port'] == 'source']
            tool_id = next((n.get('tool_id') for n in graph['nodes'] if n['kind'] == 'tool'
                            and len(parents) == 1 and n['id'] == parents[0]), None)
            catalog = client.api('GET', '/v1/model-tools')
            if not tool_id or not any(t['id'] == tool_id and t['output_type'] == self.kind for t in catalog['tools']):
                raise DesktopError('输出节点类型与所选矢量/栅格工具不符；未提交新运行')
            if feedback.isCanceled(): raise DesktopError('已取消，未运行')
            location = self.parameterAsOutputLayer(p, 'OUTPUT', ctx)
            # Modeler may wrap destinations in OutputLayerDefinition. Reject append/remap,
            # database URIs and existing files; a native output is always a new copy.
            value = p.get('OUTPUT')
            if getattr(value, 'useRemapping', lambda: False)():
                raise DesktopError('不允许追加或重映射到已有图层')
            memory = self.kind == 'vector' and location.startswith('memory:')
            dest = None if memory else Path(location)
            supported = ('.geojson', '.gpkg') if self.kind == 'vector' else ('.tif', '.tiff')
            if dest is not None and (not location or '|' in location or '://' in location or
                                     dest.suffix.lower() not in supported or dest.exists() or not dest.parent.is_dir()):
                raise DesktopError('请选择新的本地输出文件 ' + '/'.join(supported) + '，或对矢量使用临时内存图层')
            run = client.run_saved_model(pid, mid, rev, expected_inputs=receipt,
                                         cancelled=feedback.isCanceled)
            layer = client.result_layer(pid, run, output_node_id=output_id)
            with tempfile.TemporaryDirectory(prefix='geospace-model-') as stage:
                path = Path(client.download_layer(pid, layer, stage))
                if feedback.isCanceled(): raise DesktopError('已取消导出')
                if self.kind == 'vector':
                    if path.suffix.lower() != '.geojson':
                        raise DesktopError('指定输出不是矢量；请选择对应的类型化工具')
                    output = (self.copy_vector(p, ctx, feedback, path) if memory else
                              self.write_vector_file(ctx, feedback, path, dest))
                else:
                    if path.suffix.lower() != '.tif':
                        raise DesktopError('指定输出不是栅格；请选择对应的类型化工具')
                    self.copy_new_file(path, dest, feedback)
                    output = str(dest)
            return {'OUTPUT': output, 'RUN_ID': run['id']}
        except (DesktopError, ValueError, KeyError, OSError) as exc:
            raise QgsProcessingException(str(exc)) from exc

    def copy_vector(self, p, ctx, feedback, path):
        source = QgsVectorLayer(str(path), 'GeoSpace', 'ogr')
        if not source.isValid(): raise DesktopError('QGIS 无法读取矢量成果')
        sink, dest = self.parameterAsSink(p, 'OUTPUT', ctx, source.fields(), source.wkbType(), source.crs())
        if sink is None: raise DesktopError('无法创建 QGIS 矢量输出')
        for feature in source.getFeatures():
            if feedback.isCanceled(): raise DesktopError('已取消矢量输出')
            if not sink.addFeature(feature, QgsFeatureSink.FastInsert):
                raise DesktopError('写入 QGIS 要素失败：' + sink.lastError())
        if not sink.flushBuffer(): raise DesktopError('写入 QGIS 输出失败：' + sink.lastError())
        del sink
        return dest

    def write_vector_file(self, ctx, feedback, source_path, dest):
        if dest.suffix.lower() == '.geojson':
            self.copy_new_file(source_path, dest, feedback)
        else:
            with tempfile.TemporaryDirectory(prefix='geospace-gpkg-') as tmp:
                converted = Path(tmp) / 'result.gpkg'
                source = QgsVectorLayer(str(source_path), 'GeoSpace', 'ogr')
                if not source.isValid(): raise DesktopError('QGIS 无法读取矢量成果')
                options = QgsVectorFileWriter.SaveVectorOptions()
                options.driverName, options.layerName = 'GPKG', dest.stem
                options.feedback = feedback
                result = QgsVectorFileWriter.writeAsVectorFormatV3(source, str(converted), ctx.transformContext(), options)
                if result[0] != QgsVectorFileWriter.NoError:
                    raise DesktopError('写入临时 GeoPackage 失败：' + str(result[1]))
                self.copy_new_file(converted, dest, feedback)
        return str(dest)

    @staticmethod
    def copy_new_file(src, dest, feedback):
        # Create exclusively (also prevents races), so a failed/cancelled export cannot touch an existing native dataset.
        with dest.open('xb') as out:
            try:
                with src.open('rb') as source:
                    while True:
                        if feedback.isCanceled(): raise DesktopError('已取消文件输出')
                        chunk = source.read(1024 * 1024)
                        if not chunk: break
                        out.write(chunk)
                out.flush()
            except BaseException:
                out.close()
                dest.unlink(missing_ok=True)
                raise


class GeoSpaceProvider(QgsProcessingProvider):
    def id(self): return 'geospace'
    def name(self): return 'GeoSpace GIS'
    def longName(self): return 'GeoSpace 本地 GIS 工作流'
    def loadAlgorithms(self):
        self.addAlgorithm(ReviewSavedModel())
        self.addAlgorithm(RunSavedModel('vector'))
        self.addAlgorithm(RunSavedModel('raster'))
