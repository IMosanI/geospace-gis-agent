"""Shared bounded file transport; browser paths never become server paths."""
import json
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field, ValidationError
from .schemas import StrictModel
from .store import get_store
from .registry import ToolError
from . import file_resources

class FileComponent(StrictModel):
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str

class FileUpload(StrictModel):
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str = ""
    components: list[FileComponent] | None = Field(default=None, min_length=1, max_length=16)
    override_source_crs: bool = False
    repair_geometry: bool = False
    name: str | None = Field(default=None, min_length=1, max_length=200)
    layer: str | None = Field(default=None, min_length=1, max_length=200)
    source_crs: str | None = Field(default=None, pattern='^EPSG:[0-9]{4,6}$')

router = APIRouter(prefix='/v1/files')

async def payload(request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk) > file_resources.MAX_REQUEST_BYTES: raise HTTPException(413, 'file request exceeds 24 MiB')
        body.extend(chunk)
    try: return FileUpload.model_validate(json.loads(body))
    except (ValueError, UnicodeDecodeError, ValidationError): raise HTTPException(422, 'invalid file upload envelope') from None

async def operation(request, action, store=None):
    upload = await payload(request)
    try:
        if store is None: return await run_in_threadpool(action, upload)
        return await run_in_threadpool(action, upload, store)
    except ToolError as error: raise HTTPException(error.status_code, str(error)) from error
    except Exception: raise HTTPException(422, 'GIS file could not be decoded; verify format, layer and CRS') from None

@router.post('/inspect')
async def inspect_file(request: Request):
    return await operation(request, file_resources.inspect)

@router.post('/import', status_code=201)
async def import_file(request: Request, store=Depends(get_store)):
    return await operation(request, file_resources.imported, store)
