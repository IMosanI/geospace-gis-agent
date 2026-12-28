"""A deliberately bounded, editable, local-model research recipe.

Only materialized input layers and the selected model graph are portable. No
execution history, external service configuration, or source-file locations.
"""
import json
import math
from pathlib import Path
import re
from typing import Literal
from uuid import uuid4

from pydantic import Field

from .extensions import require_tool
from .model_builder.compiler import compile_model
from .model_builder.models import ModelGraph, ModelNote, ModelRecord, ModelRun, NodeId
from .reference_paths import entries
from .registry import ToolError, get_registration
from .schemas import StrictModel
from .workspace_store import now, version

# Explicit, reviewed native algorithms. New tools do not become portable
# automatically just because their provider currently says "python".
PORTABLE_TOOLS = frozenset({
    'vector.buffer', 'vector.query', 'vector.intersection',
    'raster.index', 'raster.otsu', 'raster.align', 'raster.resample',
    'raster.reclassify', 'raster.calculator', 'raster.clip_mask',
    'vector.rasterize', 'raster.polygonize',
})
_SENSITIVE_KEY = re.compile(r'^(?:access[_ -]?token|refresh[_ -]?token|session[_ -]?token|token|password|passwd|secret|client[_ -]?secret|api[_ -]?(?:key|token)|(?:aws[_ -]?)?(?:access[_ -]?key[_ -]?id|secret[_ -]?access[_ -]?key)|private[_ -]?key|authorization|cookies?|credentials?|chat(?:[_ -]?history)?|conversation(?:[_ -]?history)?|messages)$', re.I)
_SENSITIVE_VALUE = re.compile(
    r'(?:\b[a-z][a-z0-9+.-]*://|(?:^|[\s"\'])(?:[A-Za-z]:[\\/]|\\\\|/[^\s]+)|'
    r'\b(?:Bearer\s+\S+|(?:api[_ -]?key|access[_ -]?token|password|secret)\s*[:=]\s*\S+)|\bsk-[A-Za-z0-9_-]{16,})', re.I)


def check_portable_strings(value):
    """Reject obvious private locations and credentials, rather than rewrite data.

    Not a DLP scanner; exported payloads are still subject to author review.
    Free-form notes/history are omitted separately.
    """
    if isinstance(value, str):
        if _SENSITIVE_VALUE.search(value):
            raise ToolError('研究包检测到外部地址、本机路径或凭据样式文本；请先清理敏感信息。', 422)
    elif isinstance(value, dict):
        for key, item in value.items():
            if _SENSITIVE_KEY.fullmatch(key):
                raise ToolError('研究包检测到凭据或对话字段；请先清理敏感数据。', 422)
            check_portable_strings(key)
            check_portable_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            check_portable_strings(item)


class ModelVersionError(ToolError):
    """Compiled tool version differs from the archived version."""


class InputBinding(StrictModel):
    node_id: str
    layer: str = Field(pattern=r'^layer:[0-9]{1,3}$')
    resource_key: str = Field(pattern=r'^r[0-9]{3}$')
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    descriptor_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class ReferenceOutput(StrictModel):
    node_id: NodeId
    kind: Literal['vector','raster']
    feature_count: int | None = Field(default=None, ge=0, strict=True)
    width: int | None = Field(default=None, ge=1, strict=True)
    height: int | None = Field(default=None, ge=1, strict=True)
    band1_valid_count: int | None = Field(default=None, ge=0, strict=True)
    selected_count: int | None = Field(default=None, ge=0, strict=True)
    otsu_threshold: float | None = Field(default=None, allow_inf_nan=False)
    area_km2: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class ModelRecipe(StrictModel):
    method: Literal['saved-local-model']
    graph: ModelGraph
    bindings: list[InputBinding] = Field(min_length=1, max_length=64)
    tool_versions: dict[str, str]
    source_model_revision: int = Field(ge=1, strict=True)
    reference_outputs: list[ReferenceOutput] = Field(default_factory=list,max_length=64)


def check_crs_parameters(value):
    if isinstance(value, dict):
        for key, v in value.items():
            if key in ('crs', 'target_crs') and v is not None and (not isinstance(v, str) or not re.fullmatch(r'EPSG:[0-9]{4,6}', v)):
                raise ToolError('研究模型的计算坐标系必须为明确的 EPSG 代码。', 422)
            check_crs_parameters(v)
    elif isinstance(value, list):
        for v in value:
            check_crs_parameters(v)


def validate_graph(graph, versions=None, store=None):
    """No external provider, fixed resource ID or embedded runnable code."""
    check_portable_strings(graph.model_dump(mode='json'))
    if graph.notes or any(group.note for group in graph.groups):
        raise ToolError('研究包不支持自由备注或聊天记录。', 422)
    if not any(n.kind == 'input' for n in graph.nodes) or not any(n.kind == 'tool' for n in graph.nodes):
        raise ToolError('请选择有本地输入图层和处理工具的已保存模型。', 422)
    # Reject detached inputs before exporting their content.
    connected = {n.id for n in graph.nodes if n.kind == 'output'}
    for _ in graph.nodes:
        connected.update(e.source for e in graph.edges if e.target in connected)
    if any(n.id not in connected for n in graph.nodes):
        raise ToolError('请先移除没有连接到输出的节点（避免随包携带未使用的输入）。', 422)
    result = {}
    for node in graph.nodes:
        if node.kind != 'tool':
            continue
        reg = get_registration(node.tool_id)
        if (node.tool_id not in PORTABLE_TOOLS or not reg or reg.provider != 'python'
                or node.implementation_id not in ((None, 'python') if versions is None else ('python',))):
            raise ToolError('研究包只支持已批准的本地确定性工具，不支持脚本、外部服务或数据库。', 422)
        if store is not None:
            require_tool(node.tool_id, store, implementation_id='python')
        check_crs_parameters(node.parameters)
        result[node.id] = reg.spec.version
        if node.parameters.get('dataset_id') is not None:
            raise ToolError('固定资源请先替换为画板输入图层连线。', 422)
        for path, slot, value in entries(reg, node.parameters):
            if not isinstance(value, dict) or {'id', 'kind', 'version', 'node_id'}.intersection(value):
                raise ToolError('研究包的数据输入必须通过画板连线，不能固定外部资源。', 422)
            if not any(e.target == node.id and e.target_port == path for e in graph.edges):
                raise ToolError('请将研究模型的每个数据端口连接到本地输入或上游成果。', 422)
        node.implementation_id = 'python'
    if versions is not None and result != versions:
        raise ModelVersionError('研究包工具版本与当前 GIS 服务不一致，请使用导出时相同工具版本。', 409)
    return result


def reference_outputs(repo, c, project_id, saved, compiled):
    """Find an exact successful run; return only bounded, non-text scientific summaries."""
    expected = {n.id for n in saved.graph.nodes if n.kind=='output'}
    for row in c.execute("""
        SELECT record FROM gis_model_runs WHERE project_id=? AND status='succeeded'
        AND json_extract(record,'$.model_id')=? AND json_extract(record,'$.revision')=?
        ORDER BY rowid DESC LIMIT 50
    """, (project_id,saved.id,saved.revision)):
        try:
            run = ModelRun.model_validate_json(row[0])
            refs = {key:ref.model_dump(mode='json') for key,ref in run.resolved_inputs.items()}
            if (refs != compiled['resolved_inputs'] or run.tool_versions != compiled['tool_versions']
                    or run.tool_inputs != compiled['tool_inputs']
                    or {o.get('node_id') for o in run.outputs} != expected):
                continue
            summaries = []
            for output in run.outputs:
                task = repo._task(c, project_id, output['task_id'])
                if (task.status != 'succeeded' or task.model_run_id != run.id
                        or task.artifact_id != output['artifact_id']
                        or task.request.implementation_id not in (None,'python')):
                    raise ValueError('not a matching native output')
                body = c.execute('SELECT body FROM artifacts WHERE id=?',(task.artifact_id,)).fetchone()
                if body is None:
                    raise ValueError('reference output is unavailable')
                artifact = json.loads(body[0])
                fields = {'node_id':output['node_id'], 'kind':output['kind']}
                if output['kind'] == 'vector':
                    if artifact['type'] not in ('Feature','FeatureCollection'):
                        raise ValueError('output is not vector')
                    fields['feature_count'] = 1 if artifact['type']=='Feature' else len(artifact['features'])
                elif output['kind'] == 'raster' and artifact['type']=='RasterResult':
                    raster = artifact['raster']; meta = artifact.get('metadata') or {}
                    fields.update(width=raster['width'], height=raster['height'])
                    valid = raster['bands'][0].get('valid_count')
                    if type(valid) is int and valid >= 0:
                        fields['band1_valid_count'] = valid
                    for key in ('selected_count','otsu_threshold','area_km2'):
                        value=meta.get(key)
                        if type(value) in (int,float) and math.isfinite(value):
                            fields[key]=value
                else:
                    raise ValueError('unsupported reference result')
                summaries.append(ReferenceOutput.model_validate(fields))
            if len(summaries)==len(expected):
                return summaries
        except (ToolError, ValueError, KeyError, TypeError, IndexError):
            continue
    return []


def model_source(repo, connection, project, model_id, *, approved, revision, input_digest):
    from .workspace_models import LayerStyle
    if not approved:
        raise ToolError('研究包将携带模型依赖的实际输入数据，请先明确授权。', 422)
    row = connection.execute('SELECT record FROM gis_models WHERE project_id=? AND id=?',
                             (project.id, model_id)).fetchone()
    if row is None:
        raise ToolError('未找到本工程中已保存的模型。', 404)
    saved = ModelRecord.model_validate_json(row[0])
    if saved.revision != revision:
        raise ToolError('已保存模型版本已改变，请刷新模型并重新核对输入授权。', 409)
    graph = saved.graph.model_copy(deep=True)
    graph.notes = []
    for group in graph.groups:
        group.note = ''
    versions = validate_graph(graph, store=repo.store)
    selected, slots, bindings = [], {}, []
    input_nodes = [node for node in graph.nodes if node.kind == 'input']
    for node in input_nodes:
        layer = next((l for l in project.layers if l.id == node.layer_id), None)
        if not layer or layer.resource.kind not in ('raster', 'dataset', 'artifact'):
            raise ToolError('研究包输入必须为本地矢量/栅格快照。', 422)
        if layer.id not in slots:
            slots[layer.id] = len(selected)
            selected.append(layer.model_copy(update={
                'name': '研究输入 ' + str(len(selected) + 1), 'style': LayerStyle(), 'visible': True}))
    expected_input_digest = version(sorted([
        [layer.id, layer.resource.kind, layer.resource.id, layer.resource.version]
        for layer in selected], key=lambda row: row[0]))
    if expected_input_digest != input_digest:
        raise ToolError('模型输入图层数据版本已改变，请刷新并重新确认授权。', 409)
    compiled = compile_model(repo, project.id, graph)
    # The compiler performs some independent read connections. Do not use
    # parameters/statistics compiled against a concurrently rebound resource.
    expected = {n.id:selected[slots[n.layer_id]].resource.model_dump(mode='json') for n in input_nodes}
    if (any(compiled['resolved_inputs'].get(node_id) != ref for node_id,ref in expected.items()) or
            any(ref not in expected.values() for ref in compiled['resolved_inputs'].values())):
        raise ToolError('模型输入在研究包验证期间已改变，请重新核对授权。',409)
    for node in input_nodes:
        node.layer_id = 'layer:' + str(slots[node.layer_id])
        bindings.append(InputBinding(node_id=node.id, layer=node.layer_id, resource_key='r000', sha256='0'*64, descriptor_sha256='0'*64))
    return selected, ModelRecipe(method='saved-local-model', graph=graph, bindings=bindings,
                                 tool_versions=versions, source_model_revision=saved.revision,
                                 reference_outputs=reference_outputs(repo, connection, project.id, saved, compiled))


def validate_recipe(recipe, manifest, store=None, *, populate=False):
    from .workspace_models import LayerStyle, MapView
    validate_graph(recipe.graph, recipe.tool_versions, store=store)
    if (manifest.project.workspace is not None or manifest.project.view != MapView()
            or any(r.kind not in ('raster', 'vector') for r in manifest.resources)
            or any(l.style != LayerStyle() or not l.visible for l in manifest.project.layers)):
        raise ToolError('研究包只保存本地分析输入，不允许在线图层或额外视图配置。', 422)
    expected = {node.id:node.layer_id for node in recipe.graph.nodes if node.kind == 'input'}
    if len(recipe.bindings) != len(expected) or {b.node_id:b.layer for b in recipe.bindings} != expected:
        raise ToolError('研究包模型输入绑定不完整。', 422)
    layers = {'layer:'+str(i):layer for i,layer in enumerate(manifest.project.layers)}
    resources = {r.key:r for r in manifest.resources}
    if set(layers) != set(expected.values()):
        raise ToolError('研究包包含未绑定的图层。', 422)
    for b in recipe.bindings:
        layer = layers.get(b.layer)
        res = resources.get(layer.resource_key) if layer else None
        if res is None:
            raise ToolError('研究包输入资源缺失。', 422)
        descriptor_hash = version(res.descriptor)
        if populate:
            b.resource_key, b.sha256, b.descriptor_sha256 = res.key, res.sha256, descriptor_hash
        elif (b.resource_key, b.sha256, b.descriptor_sha256) != (res.key, res.sha256, descriptor_hash):
            raise ToolError('研究包输入资源绑定和 SHA-256 不一致。', 422)
    reference_ids = [item.node_id for item in recipe.reference_outputs]
    if reference_ids and (len(reference_ids)!=len(set(reference_ids)) or
            set(reference_ids)!={node.id for node in recipe.graph.nodes if node.kind=='output'}):
        raise ToolError('研究包参考结果与模型输出不一致。', 422)
    check_portable_strings(manifest.project.name)
    for res in manifest.resources:
        check_portable_strings(res.descriptor)
        if res.kind == 'vector':
            if res.descriptor.get('source') is not None or res.descriptor.get('provenance'):
                raise ToolError('研究包包含非便携矢量来源信息。', 422)
        else:
            if set(res.descriptor.get('provenance', {})) - {'source_crs_override', 'spectral'}:
                raise ToolError('研究包包含非便携栅格来源信息。', 422)
    for l in manifest.project.layers:
        check_portable_strings(l.name)


def sanitized_descriptor(descriptor, kind, name):
    update = {'name': name, 'provenance': {}}
    if kind == 'vector':
        update['source'] = None
    else:
        # Retain scientifically relevant source role identification only.
        spectral = descriptor.provenance.get('spectral', {})
        update['provenance'] = {
            'source_crs_override': descriptor.provenance.get('source_crs_override') is True,
            'spectral': {k:spectral[k] for k in ('sensor','mask_indices','roles','rgb','recognized','templates','available')
                         if k in spectral}}
        if spectral.get('continuous_semantics') == 'interpolated_binary_fraction':
            update['provenance']['spectral']['continuous_semantics'] = 'interpolated_binary_fraction'
    result = descriptor.model_copy(update=update)
    check_portable_strings(result.model_dump(mode='json'))
    return result


def check_raster_metadata(ds, descriptor):
    from .band_roles import spectral_info
    stated = descriptor.provenance.get('spectral', {}).get('continuous_semantics')
    actual = spectral_info(ds).get('continuous_semantics')
    if stated != actual:
        raise ToolError('研究包栅格连续/分类语义与源TIFF标记不一致。', 422)
    # Dynamic GDAL metadata (e.g. DERIVED_SUBDATASETS) references the current
    # temporary path and isn't source metadata. Check actual user tag domains.
    for band in (0, *ds.indexes):
        domains = set(ds.tag_namespaces(band)) - {'DERIVED_SUBDATASETS', 'IMAGE_STRUCTURE'}
        for namespace in {None, *domains}:
            check_portable_strings(ds.tags(band, ns=namespace))
    check_portable_strings(ds.descriptions)
    check_portable_strings(ds.units)


def recovered_model(project, recipe, prepared, directory):
    """Recompile against only the verified inputs in a disposable local store.

    No partially imported project becomes visible, and no model runs here.
    """
    import os
    from .store import Store
    from .workspace_store import WorkspaceStore
    graph = recipe.graph.model_copy(deep=True)
    remap = {f'layer:{i}':l.id for i,l in enumerate(project.layers)}
    for node in graph.nodes:
        if node.kind == 'input':
            node.layer_id = remap[node.layer_id]
    stage = Path(directory) / 'model-validation'
    stage.mkdir()
    store = Store(stage / 'state.sqlite3')
    repo = WorkspaceStore(store)
    raster_root = stage / 'rasters'
    raster_root.mkdir()
    with store._connect() as c:
        c.execute('INSERT INTO gis_projects VALUES (?,?)', (project.id, project.model_dump_json()))
        for res, desc, content in prepared.values():
            if res.kind == 'vector':
                store._save_dataset_in(c, desc, content)
            else:
                os.link(content, raster_root / (desc.id+'.tif'))
                c.execute('INSERT INTO managed_rasters VALUES (?,?,?)', (desc.id, desc.model_dump_json(), desc.created_at.isoformat()))
    compile_model(repo, project.id, graph)
    lines = ['仅为原包记录的参考摘要；导入未执行分析。']
    if recipe.reference_outputs:
        names={'feature_count':'要素数','width':'列','height':'行','band1_valid_count':'第一波段有效像元',
               'selected_count':'目标像元','otsu_threshold':'Otsu 阈值','area_km2':'面积 km²'}
        for output in recipe.reference_outputs[:6]:
            scalars=output.model_dump(exclude_none=True,exclude={'node_id','kind'})
            lines.append(output.node_id+'：'+'，'.join(names[k]+' '+str(value) for k,value in scalars.items()))
        if len(recipe.reference_outputs)>6:
            lines.append('其余输出的摘要见原研究包清单。')
    else:
        lines.append('没有与本模型版本、工具版本及输入资源版本完全相同的成功运行参考。')
    graph.notes.append(ModelNote(id='research-reference-summary',title='原研究包参考摘要',
                                 text='\n'.join(lines)[:2000]))
    return ModelRecord(id=str(uuid4()), project_id=project.id, graph=graph, created_at=now(), updated_at=now())
