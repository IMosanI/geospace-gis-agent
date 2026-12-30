"""Portable, non-executing MNDWI → Otsu recipe with one raster binding."""
from typing import Literal
from uuid import uuid4

from pydantic import Field

from .model_builder.models import MaskSignature, ModelGraph, ModelRecord, ReferenceOutput
from .model_builder.verification import output_signature, package_reference
from .raster_classification import Otsu
from .registry import ToolError, get_registration
from .schemas import StrictModel
from .spectral_tools import IndexInput
from .workspace_models import TaskRecord
from .workspace_store import now


class WaterRecipe(StrictModel):
    method: Literal['MNDWI-Otsu']
    source_key: Literal['r000']
    source_sha256: str = Field(pattern='^[0-9a-f]{64}$')
    index_version: str
    otsu_version: str
    index_engine: Literal['python', 'browser-raster']
    index_parameters: dict
    otsu_parameters: dict
    expected_mask_version: str = Field(pattern='^sha256:[0-9a-f]{64}$')
    expected_count: int = Field(ge=0, strict=True)
    mask_signature: MaskSignature | None = None


def validate_recipe(recipe, resource):
    if recipe.mask_signature and recipe.mask_signature.selected_count != recipe.expected_count:
        raise ToolError('参考掩膜的目标像元数量与研究包不符。', 422)
    if resource.kind != 'raster' or resource.key != recipe.source_key or resource.sha256 != recipe.source_sha256:
        raise ToolError('研究包输入影像和模型绑定不一致', 422)
    for tool, expected in [('raster.index', recipe.index_version), ('raster.otsu', recipe.otsu_version)]:
        registration = get_registration(tool)
        if not registration or registration.spec.version != expected:
            raise ToolError('研究包工具版本不一致，请使用与导出时相同版本的 GIS 服务', 409)
    ref = {'kind':'raster', 'id':'input'}
    index = IndexInput(source=ref, **recipe.index_parameters)
    threshold = Otsu(source=ref, **recipe.otsu_parameters)
    if index.band_a == index.band_b:
        raise ToolError('研究包的两个波段必须不同', 422)
    if (index.index != 'MNDWI' or threshold.band != 1
            or max(index.band_a,index.band_b) > resource.descriptor['count']):
        raise ToolError('研究包的指数类型或波段无效', 422)


def water_source(repo, connection, project, task_id):
    task = repo._task(connection, project.id, task_id)
    source = task.request.input.get('source')
    if (task.status != 'succeeded' or task.request.tool_id != 'raster.otsu'
            or not source or source.get('kind') != 'artifact' or not task.tool_version):
        raise ToolError('请选择带版本记录的 MNDWI → Otsu 成功任务', 422)
    row = connection.execute("""
        SELECT record FROM gis_tasks WHERE project_id=? AND status='succeeded'
        AND json_extract(record,'$.artifact_id')=? ORDER BY rowid LIMIT 1
    """, (project.id, source['id'])).fetchone()
    index = TaskRecord.model_validate_json(row[0]) if row else None
    if (not index or index.request.tool_id != 'raster.index' or not index.tool_version
            or index.request.input.get('index') != 'MNDWI' or not index.source_snapshot):
        raise ToolError('找不到带输入版本的上游 MNDWI 任务', 409)
    layer = next((item for item in project.layers if item.resource == index.source_snapshot), None)
    if not layer or layer.resource.kind not in ('raster','artifact'):
        raise ToolError('研究源图层已删除或已更换版本，请重新运行分析', 409)
    saved = repo.store.get_artifact(task.artifact_id)
    if not saved:
        raise ToolError('原始掩膜成果不可用', 409)
    output = saved[0]
    recipe = WaterRecipe(
        method='MNDWI-Otsu', source_key='r000', source_sha256='0'*64,
        index_version=index.tool_version, otsu_version=task.tool_version,
        index_engine=index.request.implementation_id or 'python',
        index_parameters=IndexInput.model_validate(index.request.input).model_dump(exclude={'source'}),
        otsu_parameters=Otsu.model_validate(task.request.input).model_dump(exclude={'source'},exclude_none=True),
        expected_mask_version=output['raster']['version'], expected_count=output['metadata']['selected_count'],
        mask_signature=output_signature(repo.store, output['raster']))
    return layer, recipe


def recovered_model(project, recipe):
    # Imported archives never select arbitrary tools, scripts or output targets.
    graph = ModelGraph.model_validate({
        'name':'研究复算 · MNDWI → Otsu',
        'nodes':[
            {'id':'image','kind':'input','label':'源影像','layer_id':project.layers[0].id,'position':{'x':40,'y':120}},
            {'id':'index','kind':'tool','tool_id':'raster.index','implementation_id':'python',
             'label':'MNDWI','parameters':recipe.index_parameters,'position':{'x':330,'y':120}},
            {'id':'mask','kind':'tool','tool_id':'raster.otsu','implementation_id':'python',
             'label':'Otsu','parameters':recipe.otsu_parameters,'position':{'x':620,'y':120}},
            {'id':'result','kind':'output','label':'复算 · 候选水体','position':{'x':910,'y':120}}],
        'edges':[{'id':f'e{i}','source':a,'target':b,'target_port':'source'}
                 for i,(a,b) in enumerate([('image','index'),('index','mask'),('mask','result')])],
        'notes':[{'id':'check','title':'原结果核对','position':{'x':330,'y':420},
                  'text':f'原指数引擎 {recipe.index_engine}。复算使用 GIS 服务。目标像元 {recipe.expected_count}，'
                         f'原掩膜版本 {recipe.expected_mask_version}。输入 SHA-256 {recipe.source_sha256}。'}]})
    sig = recipe.mask_signature
    output = ReferenceOutput(node_id='result', kind='raster', selected_count=recipe.expected_count,
                             width=sig.width if sig else None, height=sig.height if sig else None,
                             band1_valid_count=sig.valid_count if sig else None, mask_signature=sig)
    compiled = {'resolved_inputs': {'image': project.layers[0].resource.model_dump(mode='json')},
                'tool_versions': {'index': recipe.index_version, 'mask': recipe.otsu_version}}
    return ModelRecord(id=str(uuid4()),project_id=project.id,graph=graph,created_at=now(),updated_at=now(),
                       research_reference=package_reference(graph, compiled, [output]))
