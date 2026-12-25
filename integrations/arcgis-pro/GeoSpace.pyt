"""GeoSpace thin toolbox for ArcGIS Pro 3.0+. ArcPy is host licensed."""
import sys
import json
import hashlib
import re
import shutil
from uuid import uuid4
import tempfile
import webbrowser
from pathlib import Path
import arcpy
# Pro loads Python toolboxes by absolute path, without adding their directory.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from geospace_desktop import Client,DesktopError

class Toolbox:
    def __init__(self):self.label='GeoSpace GIS Assistant';self.alias='geospace';self.tools=[Connect,SendLayer,Ask,FetchResults,OpenWorkbench,ReviewSavedModel,RunSavedModel,RunSavedRasterModel,PublishMapBounds]

def parameter(name,label,datatype='GPString',required=True):
    return arcpy.Parameter(displayName=label,name=name,datatype=datatype,parameterType='Required' if required else 'Optional',direction='Input')

def common():
    endpoint=parameter('endpoint','GeoSpace 服务地址');endpoint.value='http://127.0.0.1:18780'
    project=parameter('project_id','GeoSpace 工程ID')
    return [endpoint,project]

def current_project():
    try:return arcpy.mp.ArcGISProject('CURRENT')
    except (OSError,RuntimeError):return None

def export_layer(layer,selected,root):
    desc=arcpy.Describe(layer)
    if hasattr(desc,'shapeType'):
        if selected and not getattr(desc,'FIDSet',''):raise DesktopError('选择集为空；没有发送整层')
        if desc.spatialReference.name=='Unknown':raise DesktopError('请先核实源坐标系')
        target=root/'snapshot.gpkg';arcpy.management.CreateSQLiteDatabase(str(target),'GEOPACKAGE')
        # CopyFeatures respects an existing layer selection. For whole layer,
        # make a private view of its catalog path, preserving user selections.
        source=layer
        temporary=None
        if not selected:
            import uuid
            temporary='geospace_'+uuid.uuid4().hex
            source=arcpy.management.MakeFeatureLayer(desc.catalogPath,temporary,getattr(layer,'definitionQuery',''))[0]
        try:arcpy.management.CopyFeatures(source,str(target/'snapshot'))
        finally:
            if temporary:arcpy.management.Delete(temporary)
        return target
    source=Path(desc.catalogPath)
    if selected:raise DesktopError('栅格没有矢量选择集')
    if source.suffix.lower() not in ('.tif','.tiff') or not source.is_file():raise DesktopError('请先导出真实GeoTIFF；不使用服务预览作为像元')
    return source

class Base:
    canRunInBackground=False
    def isLicensed(self):return arcpy.ProductInfo()!='NotInitialized'

class Connect(Base):
    label='1. 连接 / 新建GeoSpace工程';description='列出工程及ID，或显式新建工程。'
    def getParameterInfo(self):
        endpoint=common()[0];name=parameter('new_name','新工程名（留空只列出）',required=False);return [endpoint,name]
    def execute(self,p,messages):
        client=Client(p[0].valueAsText)
        if p[1].valueAsText:arcpy.AddMessage(json.dumps(client.create_project(p[1].valueAsText),ensure_ascii=False))
        else:
            for project in client.projects():arcpy.AddMessage(project['name']+' · '+project['id'])

class SendLayer(Base):
    label='2. 发送图层快照';description='发送已保存的源数据。未保存编辑请先保存；不替用户保存/丢弃。只读原图，TIFF分片传输。'
    def getParameterInfo(self):
        values=common();layer=parameter('layer','输入矢量/栅格图层',['GPFeatureLayer','GPRasterLayer'])
        mode=parameter('selected','仅选择集','GPBoolean');mode.value=False
        saved=parameter('saved','已核实编辑已保存（必选）','GPBoolean');saved.value=False
        name=parameter('name','快照名称',required=False);return values+[layer,mode,saved,name]
    def execute(self,p,messages):
        if not p[4].value:raise DesktopError('先保存所需编辑，再勾选已核实；工具不会静默保存或丢弃编辑')
        client=Client(p[0].valueAsText);root=Path(tempfile.mkdtemp(prefix='geospace-pro-'))
        try:
            file=export_layer(p[2].value,bool(p[3].value),root)
            result=client.import_file(p[1].valueAsText,file,p[5].valueAsText or arcpy.Describe(p[2].value).name+'（Pro快照）')
            arcpy.AddMessage(json.dumps(result,ensure_ascii=False))
        finally:
            import shutil
            arcpy.management.ClearWorkspaceCache();shutil.rmtree(root,ignore_errors=True)

class Ask(Base):
    label='3. 对话分析 / 生成模型';description='复用GeoSpace Agent。生成模型时仅保存草稿，审查后在工作台运行。'
    def getParameterInfo(self):
        text=parameter('request','分析请求');model=parameter('model','仅生成可审查模型','GPBoolean');model.value=False
        return common()+[text,model]
    def execute(self,p,messages):
        client=Client(p[0].valueAsText);pid=p[1].valueAsText;text=p[2].valueAsText
        if p[3].value:text='生成分析模型：核对相关输入、CRS、分辨率与单位，校验后保存草稿，不运行。目标：'+text
        client.send(pid,text)
        state=client.wait(pid,cancelled=lambda:bool(getattr(arcpy.env,'isCancelled',False)))
        for item in state['messages'][-8:]:
            if item['role']=='assistant':arcpy.AddMessage(item.get('text',''))
        if state.get('error'):raise DesktopError(state['error'])

class FetchResults(Base):
    label='4. 回载工程成果';description='按工程所属图层ID下载真实GeoJSON/GeoTIFF并加入当前地图；不回载WMS预览。'
    def getParameterInfo(self):
        focus=parameter('focus','定位结果并置顶（后台回载应关闭）','GPBoolean',False);focus.value=True
        return common()+[parameter('layer_id','成果图层ID'),parameter('directory','本地成果目录','DEFolder'),
                         parameter('resource_id','预期成果资源 ID',required=False),parameter('resource_version','预期成果版本',required=False),
                         parameter('map_key','预期本机地图标识（侧栏填写）',required=False),focus]
    def execute(self,p,messages):
        client=Client(p[0].valueAsText);pid=p[1].valueAsText
        layer=next((layer for layer in client.project(pid)['layers'] if layer['id']==p[2].valueAsText),None)
        if not layer:raise DesktopError('该工程中没有此图层ID')
        resource=layer.get('resource') or {}
        # Optional arguments preserve the manual v1 toolbox invocation. For a
        # background return, the host pins both the version and destination.
        expected_id=p[4].valueAsText if len(p)>4 else None
        expected_version=p[5].valueAsText if len(p)>5 else None
        if ((expected_id and resource.get('id')!=expected_id) or
            (expected_version and resource.get('version')!=expected_version)):
            raise DesktopError('回载前成果已改变，请刷新后重新选择')
        map_key=p[6].valueAsText if len(p)>6 else None
        focus=not (len(p)>7 and str(p[7].valueAsText).lower()=='false')
        def destination():
            if getattr(getattr(arcpy,'env',None),'isCancelled',False):
                raise DesktopError('回载已取消，不更改地图')
            project=current_project()
            if map_key:
                current=getattr(getattr(project,'activeMap',None),'URI',None)
                project_file=getattr(project,'filePath',None)
                local_key=(str(project_file).replace('/','\\')+'\n'+current) if current and project_file else ''
                if not local_key or hashlib.sha256(local_key.encode('utf-8')).hexdigest()!=map_key:
                    raise DesktopError('活动地图已变化，已停止自动回载')
            return project
        destination()
        file=client.download_layer(pid,layer,p[3].valueAsText);project=destination()
        if project and project.activeMap:
            if file.suffix=='.geojson':
                # Shapefile field names are lossy: use a file GDB for native result.
                gdb=file.parent/'geospace-results.gdb'
                if not gdb.exists():arcpy.management.CreateFileGDB(str(file.parent),gdb.name)
                target=str(gdb/('r_'+file.stem.replace('-','')))
                if not arcpy.Exists(target):
                    geo=json.loads(file.read_text(encoding='utf-8'));features=geo['features']
                    if not features:arcpy.AddMessage('成果为空，已下载原文件，不生成空地图图层');return
                    family=geometry_family(features)
                    arcpy.conversion.JSONToFeatures(str(file),target,family)
                path=target
            else:path=str(file)
            import os
            normalize=lambda value:os.path.normcase(os.path.normpath(value))
            project=destination()  # GP conversion/download may have taken time.
            if not project or not project.activeMap:raise DesktopError('回载时无活动地图')
            loaded=next((item for item in project.activeMap.listLayers() if item.supports('DATASOURCE') and normalize(item.dataSource)==normalize(path)),None)
            if loaded is None:
                loaded=project.activeMap.addDataFromPath(path)
                loaded.name=layer['name']
            if not focus:
                arcpy.AddMessage('新成果已在地图中；保留当前视图和已加载图层的显隐。');return
            loaded.name=layer['name'];loaded.visible=True
            first=project.activeMap.listLayers()[0]
            if first!=loaded:project.activeMap.moveLayer(first,loaded,'BEFORE')
            view=project.activeView
            if view is not None and hasattr(view,'getLayerExtent') and view.map.URI==project.activeMap.URI and view.camera.mode=='MAP':
                try:
                    view.camera.setExtent(view.getLayerExtent(loaded,False,True));view.camera.scale*=1.15
                except (RuntimeError,ValueError):arcpy.AddWarning('成果已加入地图，自动定位失败；请使用缩放至图层')
        arcpy.AddMessage(str(file))

class OpenWorkbench(Base):
    label='5. 打开工作台 / 模型审查';description='打开同一工程的独立Web；不做原生模型格式无损转换。'
    def getParameterInfo(self):
        view=parameter('model','打开模型构建器','GPBoolean');view.value=True;return common()+[view]
    def execute(self,p,messages):webbrowser.open(Client(p[0].valueAsText).link(p[1].valueAsText,'model' if p[2].value else None))

# These GP tools run a *saved*, versioned GeoSpace graph, not a model
# conversion or arbitrary ArcPy script. Separate typed outputs are deliberate:
# Pro ModelBuilder can feed each concrete result to the next native tool.
RECEIPT_FORMAT='geospace-pro-reviewed-model-v1'
MODEL_ID=re.compile(r'^[a-zA-Z0-9-]{1,128}$')
NODE_ID=re.compile(r'^[a-zA-Z0-9-]{1,48}$')

def geometry_family(features):
    if not features:raise DesktopError('空集合没有可推断的几何类型，未创建 Pro 要素类')
    kinds={(feature.get('geometry') or {}).get('type') for feature in features}
    # Esri JSONToFeatures infers the schema from the first GeoJSON feature.
    # Reject known field loss before writing a native result, not after.
    first=set((features[0].get('properties') or {}).keys())
    if any(not set((f.get('properties') or {}).keys())<=first for f in features[1:]):
        raise DesktopError('后续要素含首条没有的字段，直接转 FileGDB 会丢字段；请在 GeoSpace 统一字段，或使用原 GeoJSON')
    for allowed,family in [({'Point'},'POINT'),({'MultiPoint'},'MULTIPOINT'),
                           ({'LineString','MultiLineString'},'POLYLINE'),({'Polygon','MultiPolygon'},'POLYGON')]:
        if kinds<=allowed:return family
    raise DesktopError('混合、缺失或不支持的几何不能转换成同一 Pro 要素类')

def output_parameter(name,label,datatype):
    return arcpy.Parameter(name=name,displayName=label,datatype=datatype,parameterType='Derived',direction='Output')

def require_id(value,pattern=MODEL_ID):
    if not isinstance(value,str) or not pattern.fullmatch(value):raise DesktopError('工程、模型或输出节点标识无效')
    return value

def require_revision(value):
    if isinstance(value,bool) or not re.fullmatch(r'[1-9][0-9]{0,9}',str(value)):
        raise DesktopError('须指定已审查模型的正整数版本')
    return int(value)

def output_nodes(model):
    nodes=model['graph']['nodes']
    return sorted(node['id'] for node in nodes if node['kind']=='output')

def unique_keys(pairs):
    value={}
    for key,item in pairs:
        if key in value:raise DesktopError('核对单中不允许重复字段')
        value[key]=item
    return value

def read_receipt(path,pid):
    with Path(path).open('rb') as source:
        data=source.read(96*1024+1)
    if len(data)>96*1024:raise DesktopError('核对单超过 96 KiB')
    try:receipt=json.loads(data.decode('utf-8-sig'),object_pairs_hook=unique_keys)
    except (UnicodeError,ValueError):raise DesktopError('请输入由核对工具保存的有效 UTF-8 JSON 文件') from None
    if not isinstance(receipt,dict) or receipt.get('format')!=RECEIPT_FORMAT or receipt.get('project_id')!=pid:
        raise DesktopError('核对单格式或工程不匹配')
    require_id(receipt.get('model_id'));require_revision(receipt.get('revision'))
    refs=receipt.get('inputs');outputs=receipt.get('output_nodes')
    if not isinstance(refs,dict) or not refs or len(refs)>64:
        raise DesktopError('缺少已核对的模型输入资源')
    for node,ref in refs.items():
        require_id(node,NODE_ID)
        if (not isinstance(ref,dict) or set(ref)!={'kind','id','version'} or ref['kind'] not in ('dataset','artifact','raster')
            or not all(isinstance(ref[k],str) and 0<len(ref[k])<=128 for k in ('id','version'))):
            raise DesktopError('核对单中的输入资源引用无效')
    if (not isinstance(outputs,list) or not outputs or len(outputs)>64
        or any(not isinstance(item,str) for item in outputs) or len(set(outputs))!=len(outputs)):
        raise DesktopError('核对单的输出节点列表无效')
    for node in outputs:require_id(node,NODE_ID)
    return receipt

class ReviewSavedModel(Base):
    label='6. 查模型 / 保存输入核对单（不运行）'
    description='模型 ID 留空时只列出工程模型的 ID、版本和输出节点，不创建文件。指定版本则保存各输入的资源 ID/版本；先在 Web 审查完整参数。'
    def getParameterInfo(self):
        values=common()+[parameter('model_id','已保存模型 ID（留空列出）',required=False),parameter('revision','已审查模型版本','GPLong',False),
                         parameter('directory','核对单保存目录','DEFolder',False),output_parameter('receipt','输入核对单 JSON','DEFile')]
        return values
    def execute(self,p,messages):
        client=Client(p[0].valueAsText)
        pid=require_id(p[1].valueAsText)
        if not p[2].valueAsText:
            if p[3].valueAsText:raise DesktopError('先选择要核对的模型 ID')
            for m in client.models(pid):
                arcpy.AddMessage('{name} · {mid} · r{rev} · outputs: {outputs}'.format(
                    name=m['graph']['name'],mid=m['id'],rev=m['revision'],outputs=', '.join(output_nodes(m))))
            arcpy.AddMessage('仅列出模型，未创建核对单，也未执行。');return
        mid=require_id(p[2].valueAsText);revision=require_revision(p[3].valueAsText)
        if not p[4].valueAsText:raise DesktopError('请选择核对单保存目录')
        directory=Path(p[4].valueAsText)
        if not directory.is_dir():raise DesktopError('请选择已存在的核对单目录')
        model=client.model(pid,mid)
        if model['revision']!=revision:raise DesktopError('模型版本已经变化；请重新审查')
        refs=client.model_input_bindings(pid,mid,revision)
        outputs=output_nodes(model)
        if not outputs:raise DesktopError('模型没有已声明的输出节点')
        data={'format':RECEIPT_FORMAT,'project_id':pid,'model_id':mid,'revision':revision,
              'inputs':refs,'output_nodes':outputs}
        path=directory/('geospace-model-'+uuid4().hex+'.json')
        with path.open('x',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2)
        p[5].value=str(path)
        arcpy.AddMessage('未运行模型。核对输入版本及输出节点后，再使用工具 7 或 8。')
        arcpy.AddMessage(json.dumps(data,ensure_ascii=False))

class _RunReviewed(Base):
    output_kind=''
    def getParameterInfo(self):
        receipt=parameter('receipt','已核对的模型输入 JSON','DEFile');receipt.filter.list=['json']
        confirmed=parameter('reviewed','已核对模型、参数和输入版本；现在运行','GPBoolean');confirmed.value=False
        vector=self.output_kind=='vector'
        workspace=parameter('workspace','已有本地文件地理数据库' if vector else '新 TIFF 的保存目录','DEWorkspace' if vector else 'DEFolder')
        if vector:workspace.filter.list=['Local Database']
        return common()+[receipt,parameter('node','输出节点 ID（核对单中列出）'),confirmed,workspace,
                         output_parameter('dataset','GeoSpace 计算成果','DEFeatureClass' if vector else 'DERasterDataset')]
    def execute(self,p,messages):
        if str(p[4].valueAsText).lower()!='true':raise DesktopError('须明确确认已审查模型和输入版本，不会自动执行')
        client=Client(p[0].valueAsText);pid=require_id(p[1].valueAsText)
        receipt=read_receipt(p[2].valueAsText,pid);node=require_id(p[3].valueAsText,NODE_ID)
        if node not in receipt['output_nodes']:raise DesktopError('输出节点不属于核对单')
        workspace=Path(p[5].valueAsText)
        if not workspace.is_dir():raise DesktopError('输出目录/文件地理数据库不存在')
        vector=self.output_kind=='vector'
        if vector and (workspace.suffix.lower()!='.gdb' or not arcpy.Exists(str(workspace))):
            raise DesktopError('矢量成果需要已有的文件地理数据库（.gdb）')
        if not vector and workspace.suffix.lower()=='.gdb':raise DesktopError('请为 TIFF 选择普通文件目录')
        mid=receipt['model_id'];revision=require_revision(receipt['revision'])
        model=client.model(pid,mid)
        if model['revision']!=revision or node not in output_nodes(model):raise DesktopError('模型或输出节点已经变化；请重新审查')
        current_inputs=client.model_input_bindings(pid,mid,revision)
        if current_inputs!=receipt['inputs']:raise DesktopError('输入资源已重绑或版本有变；请重新生成并审查核对单')
        validate_native_output(client,model,node,self.output_kind)
        def cancelled():return bool(getattr(arcpy.env,'isCancelled',False))
        if cancelled():raise DesktopError('运行已取消，未提交模型')
        def status(run):
            if not getattr(status,'announced',False):
                status.announced=True;arcpy.AddMessage('GeoSpace 模型运行 ID：'+str(run['id']))
        # Pro's default autoCancelling terminates the Python line before a
        # remote cancellation can be requested. Let the client stop *its own*
        # in-flight run, then restore the host environment automatically.
        with arcpy.EnvManager(autoCancelling=False):
            run=client.run_saved_model(pid,mid,revision,expected_inputs=receipt['inputs'],cancelled=cancelled,on_update=status)
            if cancelled():raise DesktopError('已取消输出，请在 GeoSpace 任务列表确认运行终态：'+str(run.get('id','')))
        if run.get('status')!='succeeded':raise DesktopError('模型未成功，不返回数据集')
        out=next((o for o in run['outputs'] if o['node_id']==node),None)
        if not out or out.get('kind')!=self.output_kind:raise DesktopError('模型成功，但指定节点结果不是所需空间类型')
        layer=client.result_layer(pid,run,output_node_id=node)
        with tempfile.TemporaryDirectory(prefix='geospace-pro-model-') as temp:
            path=Path(client.download_layer(pid,layer,temp))
            if cancelled():raise DesktopError('已取消输出，未创建桌面数据集')
            name='gs_'+uuid4().hex  # Do not let an environment overwrite an old dataset.
            target=workspace/(name if vector else name+'.tif')
            if vector:
                if path.suffix.lower()!='.geojson':raise DesktopError('未取得预期矢量文件')
                data=json.loads(path.read_text(encoding='utf-8'));family=geometry_family(data.get('features',[]))
                if arcpy.Exists(str(target)):raise DesktopError('新结果名称冲突，不覆盖旧数据')
                with arcpy.EnvManager(overwriteOutput=False):
                    arcpy.conversion.JSONToFeatures(str(path),str(target),family)
            else:
                if path.suffix.lower() not in ('.tif','.tiff'):raise DesktopError('未取得预期 GeoTIFF')
                with path.open('rb') as source,target.open('xb') as dest:
                    try:shutil.copyfileobj(source,dest,1024*1024)
                    except Exception:
                        dest.close();target.unlink(missing_ok=True);raise
        p[6].value=str(target)
        arcpy.AddMessage('成功：'+run['id']+' · '+node+' · '+str(target))

def validate_native_output(client,model,node,kind):
    # The service compiler and shared client validate input bindings. Check
    # node kind *before* creating a run: a failed output coercion should not
    # execute an expensive workflow. Only direct outputs from built-in tools.
    graph=model['graph'];nodes={n['id']:n for n in graph['nodes']}
    incoming=[e['source'] for e in graph['edges'] if e['target']==node and e['target_port']=='source']
    if len(incoming)!=1 or nodes.get(incoming[0],{}).get('kind')!='tool':
        raise DesktopError('原生工具只接收具有唯一上游工具的空间输出节点')
    tool=nodes[incoming[0]]['tool_id']
    catalog=client.api('GET','/v1/model-tools')
    spec=next((s for s in catalog.get('tools',[]) if s.get('id')==tool),None)
    if not spec or spec.get('output_type')!=kind:raise DesktopError('所选节点类型与当前 GP 工具不匹配，未提交运行')

class RunSavedModel(_RunReviewed):
    label='7. 运行已审查的 GeoSpace 模型 → 要素类'
    description='无需模型密钥。按核对单锁定已绑定的输入和版本，成功后返回新的 FileGDB 要素类，可连接 ModelBuilder 下游。'
    output_kind='vector'

class RunSavedRasterModel(_RunReviewed):
    label='8. 运行已审查的 GeoSpace 模型 → 栅格'
    description='无需模型密钥。按核对单运行，成功后返回新的 GeoTIFF，可连接 ModelBuilder 下游。'
    output_kind='raster'

# One-shot, read-only counterpart to the native WPF panel. No always-on
# service in the GP toolbox, and no attempt to drive another Pro window.
def _link_camera():
    project=current_project()
    view=getattr(project,'activeView',None)
    current_map=getattr(project,'activeMap',None)
    map_uri=getattr(current_map,'URI',None)
    if (not map_uri or getattr(getattr(view,'map',None),'URI',None)!=map_uri
            or getattr(getattr(view,'camera',None),'mode',None)!='MAP'
            or getattr(current_map,'mapType',None)!='MAP'):
        raise DesktopError('请在 Pro 当前工程中打开二维地图视图；不支持布局、场景或无活动地图')
    # Native identifiers are used only to prevent cross-project snapshots.
    return (getattr(project,'filePath',None),map_uri),current_map,view


def _link_epsg(sr):
    # A factory code is not necessarily an EPSG identifier. Only label a
    # small, independently known set; refuse ESRI/private/unknown WKIDs.
    code=getattr(sr,'factoryCode',None)
    if code not in (4326,3857,4490) and not (isinstance(code,int) and (32601<=code<=32660 or 32701<=code<=32760)):
        raise DesktopError('工具 9 只识别 WGS84、Web Mercator、CGCS2000 和 WGS84 UTM；未知 WKID 不当作 EPSG')
    return 'EPSG:'+str(code)


def _link_box(extent,fallback_sr,flat):
    import math
    sr=getattr(extent,'spatialReference',None)
    code=_link_epsg(sr if sr is not None else fallback_sr)
    if fallback_sr is not None and _link_epsg(fallback_sr)!=code:raise DesktopError('范围与原生图层/地图坐标系不一致')
    try:box=[float(getattr(extent,k)) for k in ('XMin','YMin','XMax','YMax')]
    except (AttributeError,TypeError,ValueError) as exc:raise DesktopError('没有可用的二维范围') from exc
    if (not all(math.isfinite(n) for n in box) or box[0]>box[2] or box[1]>box[3]
            or (not flat and (box[0]==box[2] or box[1]==box[3]))):
        raise DesktopError('二维范围为空、非有限数或已反转')
    return code,box


def _link_selection(map_obj,layer_name):
    layers=[layer for layer in map_obj.listLayers() if getattr(layer,'isFeatureLayer',False)
            and layer.longName==layer_name]
    if len(layers)!=1:raise DesktopError('请填写当前地图内唯一的要素图层长名称（含分组）')
    layer=layers[0]
    # Freeze ONLY the selected IDs locally. Do not call getLayerExtent on a
    # mutable selection: Esri explicitly falls back to the whole layer when it
    # is empty. Every cursor below has an explicit bounded OID IN (...) filter.
    ids=layer.getSelectionSet()
    if not ids or len(ids)>4096:raise DesktopError('请先选择 1 至 4096 个要素；不会读取整层')
    if any(type(x) is not int or x<0 for x in ids):raise DesktopError('不支持非整数 OID 选区')
    desc=arcpy.Describe(layer)
    field=arcpy.AddFieldDelimiters(layer,desc.OIDFieldName)
    source_sr=desc.spatialReference
    seen=set();box=None;code=None;ordered=sorted(ids)
    for start in range(0,len(ordered),400):
        where=field+' IN ('+','.join(str(n) for n in ordered[start:start+400])+')'
        with arcpy.da.SearchCursor(layer,['OID@','SHAPE@'],where_clause=where) as rows:
            for oid,shape in rows:
                if oid not in ids or oid in seen or shape is None or getattr(shape,'pointCount',None)==0:
                    raise DesktopError('选择集或几何无效；未发送部分范围')
                this_code,part=_link_box(shape.extent,source_sr,True)
                if code is not None and code!=this_code:raise DesktopError('选区坐标系不一致')
                code=this_code;seen.add(oid)
                box=part if box is None else [min(box[0],part[0]),min(box[1],part[1]),
                                              max(box[2],part[2]),max(box[3],part[3])]
    if box is None or seen!=ids or layer.getSelectionSet()!=ids:raise DesktopError('选择集已变化，未发送部分结果')
    return code,box,len(seen)


class PublishMapBounds(Base):
    label='9. 单次发布当前视图 / 选区范围'
    description='明确共享一个二维范围到本机 GeoSpace 工程，90 秒后失效。不会共享要素、属性、OID 或文件路径，也不会持续连接。'
    def getParameterInfo(self):
        kind=parameter('kind','范围种类');kind.filter.list=['viewport','selection'];kind.value='viewport'
        layer=parameter('selection_layer','选区要素图层长名称（仅 selection；含分组）',required=False)
        consent=parameter('confirm','允许同一 GeoSpace 工程的前台客户端查看该范围','GPBoolean');consent.value=False
        return common()+[kind,layer,consent]
    def execute(self,p,messages):
        if str(p[4].valueAsText).strip().lower()!='true':raise DesktopError('请明确确认共享范围')
        kind=p[2].valueAsText
        key,map_obj,view=_link_camera()
        if kind=='viewport':
            code,bounds=_link_box(view.camera.getExtent(),map_obj.spatialReference,False);count=None
        elif kind=='selection':
            code,bounds,count=_link_selection(map_obj,p[3].valueAsText)
        else:raise DesktopError('范围种类必须是 viewport 或 selection')
        if getattr(arcpy.env,'isCancelled',False) or key!=_link_camera()[0]:
            raise DesktopError('已取消或活动工程/地图已变化；没有发布')
        sid=str(uuid4())
        payload={'host':'arcgis-pro','sequence':1,'kind':kind,'view':{'crs':code,'extent':bounds}}
        if count is not None:payload['selection_count']=count
        Client(p[0].valueAsText).publish_map_link(p[1].valueAsText,sid,payload)
        arcpy.AddMessage('一次性范围已发布：'+sid+'；在同一工程中选择该发布端。90 秒后自动失效，不会更新。')
