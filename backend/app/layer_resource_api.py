"""Small typed endpoints for recovering a missing project source."""
from fastapi import APIRouter, Request
from pydantic import Field

from .schemas import StrictModel
from .workspace_models import ResourceRef
from .workspace_api import Repo, call
from .layer_resources import project_availability, rebind
from .feature_edits import FeatureEdit, save_edits

router = APIRouter(prefix='/v1/projects', tags=['Layer resource recovery'])


@router.get('/{project_id}/layers/{layer_id}/attribute-history')
def attribute_history(project_id: str, layer_id: str, repo: Repo):
    from .attribute_history import history
    return call(history, repo, project_id, layer_id)


@router.post('/{project_id}/layers/{layer_id}/attributes')
async def attribute_edit(project_id: str, layer_id: str, request: Request, repo: Repo):
    import json
    import sqlite3
    from fastapi import HTTPException
    from fastapi.concurrency import run_in_threadpool
    from .attribute_edits import Request as EditRequest, edit_attributes
    body = bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>256*1024: raise HTTPException(413,'属性请求超过 256 KiB')
        body.extend(chunk)
    try: model = EditRequest.validate_python(json.loads(body))
    except ValueError: raise HTTPException(422,'属性请求无效') from None
    try: return await run_in_threadpool(call, edit_attributes, repo, project_id, layer_id, model)
    except sqlite3.Error: raise HTTPException(503,'GIS resource storage unavailable') from None


@router.post('/{project_id}/layers/{layer_id}/calculate-field')
async def field_calculation(project_id: str, layer_id: str, request: Request, repo: Repo):
    import json
    import sqlite3
    from fastapi import HTTPException
    from fastapi.concurrency import run_in_threadpool
    from .field_calculator import FieldCalculation, calculate_field
    body = bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>256*1024: raise HTTPException(413,'字段计算请求超过 256 KiB')
        body.extend(chunk)
    try: model = FieldCalculation.model_validate(json.loads(body))
    except ValueError: raise HTTPException(422,'字段计算请求无效') from None
    try: return await run_in_threadpool(call, calculate_field, repo, project_id, layer_id, model)
    except sqlite3.Error: raise HTTPException(503,'GIS resource storage unavailable') from None


@router.post('/{project_id}/layers/{layer_id}/selection', status_code=201)
async def selection_snapshot(project_id: str, layer_id: str, request: Request, repo: Repo):
    import json
    import sqlite3
    from fastapi import HTTPException
    from fastapi.concurrency import run_in_threadpool
    from .selection_snapshots import SelectionSnapshot, create_snapshot
    body = bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>1024*1024: raise HTTPException(413,'选择请求超过 1 MiB')
        body.extend(chunk)
    try: model = SelectionSnapshot.model_validate(json.loads(body))
    except ValueError: raise HTTPException(422,'选择请求无效') from None
    try: return await run_in_threadpool(call, create_snapshot, repo, project_id, layer_id, model)
    except sqlite3.Error: raise HTTPException(503,'GIS resource storage unavailable') from None


class LayerRebind(StrictModel):
    revision: int = Field(ge=1, strict=True)
    expected_resource: ResourceRef
    resource: ResourceRef


@router.get('/{project_id}/resource-status')
def status(project_id: str, repo: Repo):
    return call(project_availability, repo, project_id)


@router.post('/{project_id}/layers/{layer_id}/rebind')
def replace(project_id: str, layer_id: str, request: LayerRebind, repo: Repo):
    return call(rebind, repo, project_id, layer_id, request)


@router.post('/{project_id}/layers/{layer_id}/features')
async def features(project_id: str, layer_id: str, request: Request, repo: Repo):
    import json
    from fastapi import HTTPException
    from fastapi.concurrency import run_in_threadpool
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>2*1024*1024: raise HTTPException(413,'编辑请求超过 2 MiB')
        body.extend(chunk)
    try: model=FeatureEdit.model_validate(json.loads(body))
    except ValueError: raise HTTPException(422,'编辑请求无效') from None
    return await run_in_threadpool(call,save_edits,repo,project_id,layer_id,model)
