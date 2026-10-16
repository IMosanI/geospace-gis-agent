"""Bounded catalog search shared by assistants and graphical clients."""
import json
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from .catalog_search import ToolSearchInput, search_tools
from .registry import list_tools
from .store import Store, get_store

router = APIRouter(prefix='/v1/tools')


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
    return search_tools(list_tools(store), data)
