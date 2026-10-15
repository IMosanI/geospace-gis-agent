"""Small typed endpoints for recovering a missing project source."""
from fastapi import APIRouter
from pydantic import Field

from .schemas import StrictModel
from .workspace_models import ResourceRef
from .workspace_api import Repo, call
from .layer_resources import project_availability, rebind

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
