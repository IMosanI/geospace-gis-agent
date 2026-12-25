"""Read-only desktop metadata bridge. HTTP writes affect only expiring sessions."""
import json
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from .desktop_sessions import DesktopUpdate, MAX_BODY
from .desktop_outputs import completed_layers
from .workspace_api import Repo, call


router = APIRouter(prefix="/v1/projects/{project_id}", tags=["Desktop interop"])


def session_key(sid: str) -> str:
    try:
        key = UUID(sid)
    except ValueError:
        key = None
    if key is None or key.version != 4 or str(key) != sid:
        raise HTTPException(422, "session_id must be a canonical random UUIDv4")
    return sid


async def bounded_json(request: Request, limit: int):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, "desktop metadata exceeds size limit")
        data.extend(chunk)
    if not data:
        return None
    try:
        return json.loads(data)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise HTTPException(422, "invalid desktop metadata JSON") from None


@router.get("/desktop-completed-outputs")
def outputs(project_id: str, repo: Repo):
    return {"layers": call(completed_layers, repo, project_id)}


@router.get("/desktop-sessions")
def list_sessions(project_id: str, repo: Repo):
    project = call(repo.get_project, project_id)
    return {"sessions": repo.desktop_sessions.list(project)}


@router.post("/desktop-sessions/{session_id}")
async def update_session(project_id: str, session_id: str, request: Request, repo: Repo):
    sid = session_key(session_id)
    raw = await bounded_json(request, MAX_BODY)
    try:
        update = DesktopUpdate.model_validate(raw)
    except ValidationError:
        # Do not echo untrusted metadata (including rejected extra keys).
        raise HTTPException(422, "invalid desktop context: use bounded labels, counts and CRS only") from None
    project = await run_in_threadpool(call, repo.get_project, project_id)
    return call(repo.desktop_sessions.put, project, sid, update)


@router.post("/desktop-sessions/{session_id}/close")
async def close_session(project_id: str, session_id: str, request: Request, repo: Repo):
    sid = session_key(session_id)
    if await bounded_json(request, 512) not in ({}, None):
        raise HTTPException(422, "close does not accept context")
    await run_in_threadpool(call, repo.get_project, project_id)
    return call(repo.desktop_sessions.close, project_id, sid)
