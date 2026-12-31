"""Host-independent project/layer/task HTTP surface."""

import json
import sqlite3
import time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field, ValidationError
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from . import map_commands
from .scene_analysis import Analysis, analyze
from .registry import ToolError
from .store import Store, get_store
from .task_runtime import runner_for
from .schemas import StrictModel
from .style_files import StyleFileExport
from .workspace_models import Identifier, LayerCreate, LayerUpdate, ProjectCreate, ProjectUpdate, TaskCreate, DrawingCreate
from .workspace_store import WorkspaceStore
from .agent_spatial import Study, compare
from .cartography_engine.plates import Plate, produce

router = APIRouter(prefix="/v1/projects", tags=["GIS workspace"])


def repository(store: Store = Depends(get_store)):
    # First access after a restart resumes persisted queued/expired work.
    return runner_for(store).repository


Repo = Annotated[WorkspaceStore, Depends(repository)]


def tool_validation_response(error, tool_id):
    from .preflight import validation_issues
    from .registry import get_registration
    issues = validation_issues(error, get_registration(tool_id))
    return JSONResponse(status_code=422, content={'detail': issues[0]['message'], 'issues': issues})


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


@router.get("/{project_id}/sync/{since}")
def changes(project_id: str, since: int, repo: Repo):
    from .project_sync import delta
    return call(delta,repo,project_id,since)


@router.patch("/{project_id}")
def update_project(project_id: str, request: ProjectUpdate, repo: Repo):
    return call(repo.update_project, project_id, request)


@router.get("/{project_id}/context")
def context(project_id: str, repo: Repo, detail: Literal["full", "summary"] = Query(default="full")):
    return call(repo.project_context, project_id, detail=detail)


class RasterPanelRequest(StrictModel):
    tool_id: Identifier
    action: Literal["open", "image", "preview"]
    layer_id: Identifier
    version: Identifier
    params: dict[str, Any] = Field(default_factory=dict)


@router.post("/{project_id}/tool-panel")
def raster_tool_panel(project_id: str, request: RasterPanelRequest, repo: Repo):
    """Read-only interactive previews. Publication still uses the task API."""
    from .extensions import require_tool
    from .registry import get_registration
    from .resource_models import RasterRef

    call(require_tool, request.tool_id, repo.store)
    panel = get_registration(request.tool_id).raster_panel
    if panel is None:
        raise HTTPException(404, "该工具未注册影像面板")
    project = call(repo.get_project, project_id)
    layer = next((item for item in project.layers if item.id == request.layer_id), None)
    if layer is None:
        raise HTTPException(404, "工程中找不到该图层")
    if layer.resource.version != request.version:
        raise HTTPException(409, "影像已更新，请刷新后重新预览")
    if layer.resource.kind not in ("raster", "artifact") or "source" in request.params:
        raise HTTPException(422, "请选择当前工程中的栅格图层")
    if call(repo.resource_info, layer.resource, metadata_only=True)["kind"] != "raster":
        raise HTTPException(422, "所选成果不是栅格")
    source = RasterRef(kind=layer.resource.kind, id=layer.resource.id)
    try:
        return panel(request.action, request.params, source, repo.store)
    except ToolError as error:
        raise HTTPException(error.status_code, str(error)) from error
    except ValidationError as error:
        raise HTTPException(422, error.errors()[0]["msg"]) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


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


@router.post("/{project_id}/layers/{layer_id}/style-file/import")
async def import_layer_style_file(project_id: str, layer_id: str, request: Request, repo: Repo):
    from . import style_files
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > style_files.MAX_STYLE_FILE_BYTES + 64 * 1024:
            raise HTTPException(413, "样式文件超过 2 MiB 限制")
        body.extend(chunk)
    try:
        payload = style_files.StyleFileImport.model_validate(json.loads(body))
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_context=False, include_input=False)) from error
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, "样式导入请求必须是有效 JSON") from None
    return await run_in_threadpool(call, style_files.import_layer_style_file, repo, project_id, layer_id, payload)


@router.post("/{project_id}/layers/{layer_id}/style-file/export")
def export_layer_style_file(project_id: str, layer_id: str, request: StyleFileExport, repo: Repo):
    from . import style_files
    return call(style_files.export_layer_style_file, repo, project_id, layer_id, request.format)


@router.delete("/{project_id}/layers/{layer_id}")
def delete_layer(project_id: str, layer_id: str, revision: int, repo: Repo):
    return call(repo.update_layer, project_id, layer_id, revision=revision, delete=True)


@router.get("/{project_id}/layers/{layer_id}/content")
def content(project_id: str, layer_id: str, repo: Repo):
    return call(repo.layer_content, project_id, layer_id)


@router.get("/{project_id}/layers/{layer_id}/terrain/{raster_id}/{z}/{x}/{y}.png")
def dem_tile(
    project_id: str,
    layer_id: str,
    raster_id: str,
    z: int,
    x: int,
    y: int,
    repo: Repo,
    base: float = Query(default=0.0, ge=-12000.0, le=12000.0),
    clamp: Annotated[int, Query(ge=0, le=1)] = 0,
):
    from .terrain_tiles import project_tile
    return Response(
        call(project_tile, repo, project_id, layer_id, raster_id, z, x, y, base_elevation=base, clamp_below_base=bool(clamp)),
        media_type="image/png",
    )


@router.get("/{project_id}/layers/{layer_id}/preview.png")
def layer_preview(project_id: str, layer_id: str, repo: Repo, pane: Annotated[str | None, Query(pattern="^p[1-4]$")] = None, style: Annotated[str | None, Query(pattern=r"^[0-9a-f]{64}$")] = None):
    legend = {}
    pixels = call(repo.layer_preview, project_id, layer_id, legend, style, pane)
    headers = {"Cache-Control": "no-store"}
    if legend:
        headers["X-Geospace-Raster-Legend"] = json.dumps(legend, separators=(",", ":"))
    return Response(pixels, media_type="image/png", headers=headers)


class TaskPreflight(StrictModel):
    tool_id: Identifier
    implementation_id: Identifier | None = None
    input: dict[str, Any]
    use_cache: bool = Field(default=False, strict=True)


def _notify_runner(store):
    notify = getattr(runner_for(store), "notify", None)
    if callable(notify):
        notify()


def _task_wait_done(task):
    if task.status not in ("queued", "running", "cancelling"):
        return True
    if task.status == "queued" and task.execution and task.execution.get("location") == "browser":
        return True
    if task.status == "queued" and task.request.tool_id == "python.run" and not (task.execution or {}).get("confirmed"):
        return True
    return False


@router.post("/{project_id}/tasks/preflight")
async def preflight(project_id: str, request: Request, repo: Repo):
    from .preflight import preflight_task
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 1024 * 1024:
            raise HTTPException(413, "preflight request exceeds 1 MiB")
        body.extend(chunk)
    try:
        payload = TaskPreflight.model_validate(json.loads(body))
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_context=False, include_input=False)) from error
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, "preflight request must contain valid JSON") from None
    return await run_in_threadpool(
        call,
        preflight_task,
        repo,
        project_id,
        tool_id=payload.tool_id,
        raw_input=payload.input,
        implementation_id=payload.implementation_id,
        use_cache=payload.use_cache,
    )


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
    try:
        task = repo.create_task(project_id, payload)
    except ValidationError as error:
        return tool_validation_response(error, payload.tool_id)
    except ToolError as error:
        raise HTTPException(error.status_code, str(error)) from error
    _notify_runner(repo.store)
    return task


@router.get("/{project_id}/tasks")
def tasks(project_id: str, repo: Repo, limit: int=Query(100,ge=1,le=100), offset: int=Query(0,ge=0,le=10000000)):
    rows=call(repo.list_tasks,project_id,limit+1,offset)
    return {"tasks": rows[:limit], **({"next_offset": offset+limit} if len(rows)>limit else {})}


@router.get("/{project_id}/tasks/{task_id}")
def task(project_id: str, task_id: str, repo: Repo):
    return call(repo.get_task, project_id, task_id)


@router.get("/{project_id}/tasks/{task_id}/wait")
def wait_task(project_id: str, task_id: str, repo: Repo, timeout: int = Query(default=30, ge=1, le=60)):
    deadline = time.monotonic() + timeout
    runner = runner_for(repo.store)
    waiter = getattr(runner, "wait_state_change", None)
    while True:
        current = call(repo.get_task, project_id, task_id)
        if _task_wait_done(current):
            return current
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return current
        if callable(waiter):
            waiter(min(1.0, remaining))
        else:
            time.sleep(min(0.1, remaining))


@router.post("/{project_id}/tasks/{task_id}/cancel")
def cancel_task(project_id: str, task_id: str, repo: Repo):
    cancelled = call(repo.cancel_task, project_id, task_id)
    _notify_runner(repo.store)
    return cancelled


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
    confirmed = call(confirm,repo,project_id,task_id,request.review_hash)
    _notify_runner(repo.store)
    return confirmed


@router.get('/{project_id}/python/environment')
def python_environment(project_id: str,repo: Repo):
    from .extensions import require_tool
    from .python_gis import environment
    call(repo.get_project,project_id)
    call(require_tool,'python.env',repo.store)
    return environment(None,repo.store)[0]


@router.get("/{project_id}/map-state")
def map_state(project_id: str, repo: Repo):
    return call(map_commands.status, repo, project_id)


@router.post("/{project_id}/map-command")
def map_command(project_id: str, request: map_commands.MapCommand, repo: Repo):
    return call(map_commands.execute, repo, project_id, request)


@router.get("/{project_id}/layers/{layer_id}/imagery")
def image_info(project_id: str, layer_id: str, repo: Repo, pane: str | None = None):
    from .imagery_tiles import project_image
    return call(project_image,repo,project_id,layer_id,pane)


@router.get("/{project_id}/layers/{layer_id}/imagery/{key}/{z}/{x}/{y}.png")
def image_tile(project_id: str, layer_id: str, key: str, z: int, x: int, y: int, repo: Repo, pane: str | None = None):
    from .imagery_tiles import project_image
    return Response(call(project_image,repo,project_id,layer_id,pane,key,(z,x,y)),media_type='image/png')


class ProfileRequest(StrictModel):
    start: tuple[Annotated[float,Field(ge=-180,le=180)],Annotated[float,Field(ge=-90,le=90)]]
    end: tuple[Annotated[float,Field(ge=-180,le=180)],Annotated[float,Field(ge=-90,le=90)]]


@router.post("/{project_id}/layers/{layer_id}/profile")
def profile(project_id: str,layer_id: str,request: ProfileRequest,repo: Repo):
    from .terrain_tiles import terrain_profile
    return call(terrain_profile,repo,project_id,layer_id,request.start,request.end)


@router.post("/{project_id}/map-plan")
def map_plan(project_id: str,request: map_commands.MapPlan,repo: Repo):
    return call(map_commands.plan,repo,project_id,request)


@router.post("/{project_id}/layers/{layer_id}/scene-analysis")
def analyze_scene(project_id: str,layer_id: str,request: Analysis,repo: Repo):
    return call(analyze,repo,project_id,layer_id,request)




@router.post("/{project_id}/spatial-study")
def spatial_study(project_id: str, request: Study, repo: Repo):
    return call(compare,repo,project_id,request)


@router.post("/{project_id}/spatial-archive")
def spatial_archive(project_id: str, request: Study, repo: Repo):
    from tempfile import TemporaryFile
    from fastapi.responses import StreamingResponse
    from starlette.background import BackgroundTask

    stream = TemporaryFile()
    try:
        call(compare, repo, project_id, request, stream)
        return StreamingResponse(iter(lambda: stream.read(1024*1024), b''), media_type='application/zip',
                                 background=BackgroundTask(stream.close))
    except BaseException:
        stream.close()
        raise




@router.post("/{project_id}/publication")
def publication(project_id: str, request: Plate, repo: Repo):
    return call(produce,repo,project_id,request)
