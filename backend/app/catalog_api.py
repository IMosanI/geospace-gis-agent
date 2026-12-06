"""Bounded catalog search shared by assistants and graphical clients."""
import json
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from .catalog_search import ToolSearchInput, search_tools
from .registry import get_registration, list_tools
from .store import Store, get_store

router = APIRouter(prefix='/v1/tools')


def _project_kinds(store: Store, project_id: str) -> dict[str, bool]:
    from .workspace_store import WorkspaceStore
    from .registry import ToolError
    repo = WorkspaceStore(store)
    try:
        ctx = repo.project_context(project_id, detail='summary')
    except ToolError as error:
        raise HTTPException(error.status_code, str(error)) from error
    kinds = {'vector': False, 'raster': False, 'cloud': False, 'connection': False}
    for layer in ctx.get('layers', []):
        if layer.get('availability', 'ready') != 'ready':
            continue
        k = layer.get('kind')
        if k in ('vector', 'raster'):
            kinds[k] = True
    if ctx.get('earthengine_scenes'):
        kinds['cloud'] = True
    if ctx.get('connections'):
        kinds['connection'] = True
    return kinds


@router.post('/search')
async def search(request: Request, store: Store = Depends(get_store)):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 8192:
            raise HTTPException(413, 'tool search request exceeds 8 KiB')
        body.extend(chunk)
    try:
        data = ToolSearchInput.model_validate(json.loads(body))
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_context=False, include_input=False)) from None
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, 'tool search requires valid JSON') from None

    project_kinds = _project_kinds(store, data.project_id) if data.project_id else None
    need_reg = data.include_compact_schema or project_kinds is not None
    return search_tools(
        list_tools(store),
        data,
        project_kinds=project_kinds,
        registry_lookup=get_registration if need_reg else None,
    )
