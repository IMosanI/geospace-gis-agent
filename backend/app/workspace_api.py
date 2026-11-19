"""Host-independent project/layer/task HTTP surface."""

import json
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ValidationError
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from .registry import ToolError
from .store import Store, get_store
from .task_runtime import runner_for
from .workspace_models import LayerCreate, LayerUpdate, ProjectCreate, ProjectUpdate, TaskCreate, DrawingCreate
from .workspace_store import WorkspaceStore

router = APIRouter(prefix="/v1/projects", tags=["GIS workspace"])


def repository(store: Store = Depends(get_store)):
    # First access after a restart resumes persisted queued/expired work.
    return runner_for(store).repository


Repo = Annotated[WorkspaceStore, Depends(repository)]


def call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ToolError as error:
        raise HTTPException(error.status_code, str(error)) from error
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_context=False, include_input=False)) from error


@router.get("")
def projects(repo: Repo):
    return {"projects": repo.list_projects()}


@router.post("", status_code=201)
def create_project(request: ProjectCreate, repo: Repo):
    return repo.create_project(request)


@router.get("/{project_id}")
def project(project_id: str, repo: Repo):
    return call(repo.get_project, project_id)


@router.patch("/{project_id}")
def update_project(project_id: str, request: ProjectUpdate, repo: Repo):
    return call(repo.update_project, project_id, request)


@router.get("/{project_id}/context")
def context(project_id: str, repo: Repo):
    return call(repo.project_context, project_id)


@router.post("/{project_id}/layers", status_code=201)
def add_layer(project_id: str, request: LayerCreate, repo: Repo):
    return call(repo.add_layer, project_id, request)


@router.post('/{project_id}/drawings',status_code=201)
async def drawing(project_id: str, request: Request, repo: Repo):
    body = bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk) > 1024*1024: raise HTTPException(413,'drawing request exceeds 1 MiB')
        body.extend(chunk)
    try: model = DrawingCreate.model_validate(json.loads(body))
    except (ValueError,UnicodeDecodeError): raise HTTPException(422,'invalid drawing request') from None
    try: return await run_in_threadpool(call,repo.save_drawing,project_id,model)
    except sqlite3.Error: raise HTTPException(503,'GIS resource storage unavailable') from None


@router.patch("/{project_id}/layers/{layer_id}")
def edit_layer(project_id: str, layer_id: str, request: LayerUpdate, repo: Repo):
    return call(repo.update_layer, project_id, layer_id, request)


@router.delete("/{project_id}/layers/{layer_id}")
def delete_layer(project_id: str, layer_id: str, revision: int, repo: Repo):
    return call(repo.update_layer, project_id, layer_id, revision=revision, delete=True)


@router.get("/{project_id}/layers/{layer_id}/content")
def content(project_id: str, layer_id: str, repo: Repo):
    return call(repo.layer_content, project_id, layer_id)


@router.get("/{project_id}/layers/{layer_id}/preview.png")
def layer_preview(project_id: str, layer_id: str, repo: Repo, style: Annotated[str | None, Query(pattern=r"^[0-9a-f]{64}$")] = None):
    legend = {}
    pixels = call(repo.layer_preview, project_id, layer_id, legend, style)
    headers = {"Cache-Control": "no-store"}
    if legend:
        headers["X-Geospace-Raster-Legend"] = json.dumps(legend, separators=(",", ":"))
    return Response(pixels, media_type="image/png", headers=headers)


@router.post("/{project_id}/tasks", status_code=202)
async def submit_task(project_id: str, request: Request, repo: Repo):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 1024 * 1024:
            raise HTTPException(413, "task request exceeds 1 MiB")
        body.extend(chunk)
    try:
        payload = TaskCreate.model_validate(json.loads(body))
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_context=False, include_input=False)) from error
    except (ValueError, UnicodeDecodeError) as error:
        raise HTTPException(422, "task request must contain valid JSON") from error
    task = call(repo.create_task, project_id, payload)
    runner_for(repo.store)
    return task


@router.get("/{project_id}/tasks")
def tasks(project_id: str, repo: Repo):
    return {"tasks": call(repo.list_tasks, project_id)}


@router.get("/{project_id}/tasks/{task_id}")
def task(project_id: str, task_id: str, repo: Repo):
    return call(repo.get_task, project_id, task_id)


@router.post("/{project_id}/tasks/{task_id}/cancel")
def cancel_task(project_id: str, task_id: str, repo: Repo):
    return call(repo.cancel_task, project_id, task_id)


@router.get("/{project_id}/tasks/{task_id}/events")
def events(project_id: str, task_id: str, repo: Repo, after: int = Query(default=0, ge=0)):
    return {"events": call(repo.task_events, project_id, task_id, after)}


@router.get('/{project_id}/tasks/{task_id}/diagnostics')
def diagnostics(project_id: str, task_id: str, repo: Repo):
    from .task_diagnostics import read_logs
    return call(read_logs, repo, project_id, task_id)


from .schemas import StrictModel
from pydantic import Field


class PythonConfirmation(StrictModel):
    review_hash: str = Field(pattern=r'^[0-9a-f]{64}$')


@router.post('/{project_id}/tasks/{task_id}/confirm-python')
def confirm_python(project_id: str,task_id: str,request: PythonConfirmation,repo: Repo):
    from .python_gis import confirm
    return call(confirm,repo,project_id,task_id,request.review_hash)


@router.get('/{project_id}/python/environment')
def python_environment(project_id: str,repo: Repo):
    from .extensions import require_tool
    from .python_gis import environment
    call(repo.get_project,project_id)
    call(require_tool,'python.env',repo.store)
    return environment(None,repo.store)[0]
