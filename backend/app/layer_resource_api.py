"""Small typed endpoints for recovering a missing project source."""
from fastapi import APIRouter, Request
from pydantic import Field

from .schemas import StrictModel
from .workspace_models import ResourceRef
from .workspace_api import Repo, call
from .layer_resources import project_availability, rebind
from .feature_edits import FeatureEdit, save_edits

router = APIRouter(prefix='/v1/projects', tags=['Layer resource recovery'])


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
