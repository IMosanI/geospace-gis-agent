"""Public processing-model API shared by DSH, web and future desktop clients."""
import base64
import binascii
import json
import time
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from ..workspace_api import Repo, call, _notify_runner
from ..task_runtime import runner_for
from .models import ModelGraph, ModelSave, ModelValidate, ModelRunCreate, MaskVerificationRequest
from .compiler import compile_model, model_catalog, GraphError
from .desktop_interop import (
    MAX_ATBX_BYTES,
    MAX_MODEL3_BYTES,
    DesktopModelExportRequest,
    DesktopModelImportRequest,
    export_arcgis_atbx,
    export_arcpy_script,
    export_qgis_model3,
    parse_arcgis_atbx,
    parse_qgis_model3,
)
from .store import ModelRepository, input_review
from ..store import Store, get_store

router=APIRouter(tags=['Processing models'])

async def raw_body(request, max_bytes: int = 256 * 1024):
    payload=bytearray()
    async for chunk in request.stream():
        if len(payload)+len(chunk)>max_bytes:
            limit_label = f'{max_bytes // (1024 * 1024)} MiB' if max_bytes >= 1024 * 1024 else f'{max_bytes // 1024} KiB'
            raise HTTPException(413,f'模型请求不能超过 {limit_label}')
        payload.extend(chunk)
    try:return json.loads(payload)
    except (ValueError,UnicodeDecodeError):raise HTTPException(422,'模型请求必须为有效 JSON') from None

def validate_payload(raw, model):
    try:return model.model_validate(raw)
    except ValidationError as error:raise HTTPException(422,error.errors(include_context=False,include_input=False)) from error

async def body(request, model, max_bytes: int = 256 * 1024):
    return validate_payload(await raw_body(request, max_bytes=max_bytes), model)

@router.get('/v1/model-tools')
def catalog(store: Store = Depends(get_store)):return model_catalog(store)

@router.get('/v1/projects/{project_id}/models')
def models(project_id:str,repo:Repo):return {'models':call(ModelRepository(repo).list_models,project_id)}

@router.post('/v1/projects/{project_id}/models/validate')
async def validate(project_id:str,request:Request,repo:Repo):
    raw=await raw_body(request)
    probe_engines=False
    if isinstance(raw,dict) and 'graph' in raw and 'nodes' not in raw:
        reviewed=validate_payload(raw, ModelValidate)
        graph,probe_engines=reviewed.graph,reviewed.probe_engines
    else:
        graph=validate_payload(raw,ModelGraph)
    try:
        warnings, input_names = [], {}
        compiled = await run_in_threadpool(compile_model, repo, project_id, graph,
                                           probe_engines=probe_engines, warnings=warnings, input_names=input_names)
        return {'valid': True, 'issues': [], 'warnings': warnings, 'input_names': input_names,
                'input_review': input_review(graph, compiled['resolved_inputs']), **compiled}
    except GraphError as error:return {'valid':False,'issues':[{'node_id':error.node_id,'message':str(error)}]}
    except (ValueError,ToolError) as error:return {'valid':False,'issues':[{'message':str(error)}]}

@router.post('/v1/projects/{project_id}/models/import-desktop')
async def import_desktop_model(project_id:str,request:Request,repo:Repo):
    payload=await body(request,DesktopModelImportRequest,max_bytes=6*1024*1024)
    call(repo.get_project,project_id)
    lower_name=payload.filename.strip().casefold()
    if lower_name.endswith('.model3'):
        xml_text=payload.content_text
        if xml_text is None and payload.content_base64 is not None:
            try:
                raw=base64.b64decode(payload.content_base64,validate=True)
            except (binascii.Error,ValueError):
                raise HTTPException(400,'QGIS .model3 Base64 内容无效') from None
            if len(raw)>MAX_MODEL3_BYTES:
                raise HTTPException(413,'QGIS 模型文件不能超过 2 MiB。')
            try:
                xml_text=raw.decode('utf-8')
            except UnicodeDecodeError:
                raise HTTPException(400,'QGIS .model3 文件必须为 UTF-8 编码文本') from None
        if not xml_text:
            raise HTTPException(400,'缺少 QGIS .model3 文件内容')
        return call(parse_qgis_model3,xml_text,payload.filename)
    if lower_name.endswith('.atbx'):
        if not payload.content_base64:
            raise HTTPException(400,'缺少 ArcGIS .atbx 工具箱压缩内容')
        try:
            zip_bytes=base64.b64decode(payload.content_base64,validate=True)
        except (binascii.Error,ValueError):
            raise HTTPException(400,'ArcGIS .atbx Base64 内容无效') from None
        if len(zip_bytes)>MAX_ATBX_BYTES:
            raise HTTPException(413,'ArcGIS .atbx 工具箱文件不能超过 4 MiB。')
        return call(parse_arcgis_atbx,zip_bytes,payload.filename,payload.model_name)
    raise HTTPException(400,'仅支持导入 QGIS (.model3) 或 ArcGIS Pro (.atbx) 模型文件')

@router.post('/v1/projects/{project_id}/models/export-desktop')
async def export_desktop_model(project_id:str,request:Request,repo:Repo):
    payload=await body(request,DesktopModelExportRequest,max_bytes=512*1024)
    call(repo.get_project,project_id)
    if payload.format=='qgis_model3':
        from ..extensions import tool_enabled
        return await run_in_threadpool(call, lambda: export_qgis_model3(
            payload.graph, resolve_processing=tool_enabled('qgis.run',repo.store)))
    if payload.format=='arcgis_atbx':
        return call(export_arcgis_atbx,payload.graph)
    return call(export_arcpy_script,payload.graph)

from ..registry import ToolError

@router.post('/v1/projects/{project_id}/models',status_code=201)
async def save(project_id:str,request:Request,repo:Repo):
    raw=await raw_body(request)
    if isinstance(raw,dict) and 'graph' not in raw and 'nodes' in raw:
        payload=ModelSave(graph=validate_payload(raw,ModelGraph))
    else:
        payload=validate_payload(raw,ModelSave)
    return call(ModelRepository(repo).save_model,project_id,payload)

@router.get('/v1/projects/{project_id}/models/{model_id}')
def model(project_id:str,model_id:str,repo:Repo):return call(ModelRepository(repo).get_model,project_id,model_id)

@router.patch('/v1/projects/{project_id}/models/{model_id}')
async def update(project_id:str,model_id:str,request:Request,repo:Repo):return call(ModelRepository(repo).save_model,project_id,await body(request,ModelSave),model_id)

@router.delete('/v1/projects/{project_id}/models/{model_id}')
def delete(project_id:str,model_id:str,repo:Repo,revision:int=Query(ge=1)):return call(ModelRepository(repo).delete_model,project_id,model_id,revision)

@router.post('/v1/projects/{project_id}/model-runs',status_code=202)
async def run(project_id:str,request:Request,repo:Repo):
    created = await run_in_threadpool(call,ModelRepository(repo).create_run,project_id,await body(request,ModelRunCreate))
    _notify_runner(repo.store)
    return created

@router.get('/v1/projects/{project_id}/model-runs')
def runs(project_id:str,repo:Repo):return {'runs':call(ModelRepository(repo).list_runs,project_id)}

@router.get('/v1/projects/{project_id}/model-runs/{run_id}')
def get_run(project_id:str,run_id:str,repo:Repo):return call(ModelRepository(repo).get_run,project_id,run_id)

@router.post('/v1/projects/{project_id}/model-runs/{run_id}/verify')
async def verify(project_id: str, run_id: str, request: Request, repo: Repo):
    from .verification import verify_output
    options = await body(request, MaskVerificationRequest, max_bytes=8 * 1024)
    return await run_in_threadpool(call, verify_output, ModelRepository(repo), project_id, run_id, options)


@router.get('/v1/projects/{project_id}/model-runs/{run_id}/wait')
def wait_run(project_id:str,run_id:str,repo:Repo,timeout:int=Query(default=30,ge=1,le=60)):
    deadline=time.monotonic()+timeout
    models=ModelRepository(repo)
    runner=runner_for(repo.store)
    waiter=getattr(runner,'wait_state_change',None)
    while True:
        current=call(models.get_run,project_id,run_id)
        if current.status not in ('queued','running','cancelling'):
            return current
        remaining=deadline-time.monotonic()
        if remaining<=0:
            return current
        if callable(waiter):
            waiter(min(1.0,remaining))
        else:
            time.sleep(min(0.1,remaining))

@router.post('/v1/projects/{project_id}/model-runs/{run_id}/cancel')
def cancel(project_id:str,run_id:str,repo:Repo):
    cancelled = call(ModelRepository(repo).cancel_run,project_id,run_id)
    _notify_runner(repo.store)
    return cancelled
