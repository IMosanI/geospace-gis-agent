"""Shared bounded file transport; browser paths never become server paths."""
import json
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field, ValidationError, model_validator
import math
from .schemas import StrictModel
from .store import get_store
from .registry import ToolError
from . import file_resources
from .csv_points import CsvOptions

class FileComponent(StrictModel):
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str



class ImportProjection(StrictModel):
    # Omitted target keeps source CRS. Source overrides only repair declarations.
    target_crs: str | None = Field(default=None, pattern=r'^EPSG:[0-9]{4,6}$')
    resolution: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    resampling: Literal['nearest','bilinear','cubic'] | None = None


class FileUpload(ImportProjection):
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str = ""
    components: list[FileComponent] | None = Field(default=None, min_length=1, max_length=16)
    override_source_crs: bool = False
    repair_geometry: bool = False
    name: str | None = Field(default=None, min_length=1, max_length=200)
    layer: str | None = Field(default=None, min_length=1, max_length=200)
    source_crs: str | None = Field(default=None, pattern='^EPSG:[0-9]{4,6}$')
    csv: CsvOptions | None = None
    filter_bounds: tuple[float,float,float,float] | None = None
    feature_offset: int = Field(default=0,ge=0,le=1000000,strict=True)
    feature_limit: int | None = Field(default=None,ge=1,le=10000,strict=True)

    @model_validator(mode='after')
    def bounded_filter(self):
        if self.feature_offset and self.feature_limit is None:raise ValueError('分批偏移需要明确每批要素数')
        if self.filter_bounds is not None:
            w,s,e,n=self.filter_bounds
            if not all(math.isfinite(v) for v in self.filter_bounds) or not -180<=w<e<=180 or not -90<=s<n<=90:raise ValueError('筛选范围必须是 WGS84 西南东北坐标')
        return self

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
    except Exception: raise HTTPException(422, 'GIS 文件解码失败，请检查文件是否损坏、格式、图层和坐标系') from None

@router.post('/inspect')
async def inspect_file(request: Request):
    return await operation(request, file_resources.inspect)

@router.post('/import', status_code=201)
async def import_file(request: Request, store=Depends(get_store)):
    return await operation(request, file_resources.imported, store)


# Each chunk remains bounded JSON for the DSH gateway; original TIFF bytes are
# streamed to private managed files and never assembled as one base64 request.
from . import large_rasters

class UploadStart(StrictModel):
    filename: str = Field(min_length=1, max_length=200)
    size: int = Field(ge=8, le=large_rasters.MAX_UPLOAD_BYTES, strict=True)
    sha256: str | None = Field(default=None, pattern='^[0-9a-f]{64}$')

class UploadChunk(StrictModel):
    offset: int = Field(ge=0, strict=True)
    content_base64: str

class UploadFinalize(ImportProjection):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    source_crs: str | None = Field(default=None, pattern='^EPSG:[0-9]{4,6}$')
    override_source_crs: bool = False

async def upload_payload(request, model, maximum=8192):
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>maximum:
            raise HTTPException(413,'upload request exceeds its bounded chunk limit')
        body.extend(chunk)
    try:
        return model.model_validate(json.loads(body))
    except (ValueError,UnicodeDecodeError,ValidationError):
        raise HTTPException(422,'invalid upload envelope') from None

async def upload_operation(action,*args):
    try:
        return await run_in_threadpool(action,*args)
    except ToolError as error:
        raise HTTPException(error.status_code,str(error)) from error
    except Exception:
        raise HTTPException(422,'TIFF upload could not be processed; verify file, completeness and source CRS') from None

@router.post('/uploads',status_code=201)
async def upload_start(request:Request,store=Depends(get_store)):
    envelope=await upload_payload(request,UploadStart)
    return await upload_operation(large_rasters.start,store,envelope)

@router.post('/uploads/{id}/chunks')
async def upload_chunk(id:str,request:Request,store=Depends(get_store)):
    envelope=await upload_payload(request,UploadChunk,6*1024*1024)
    return await upload_operation(large_rasters.append,store,id,envelope)

@router.post('/uploads/{id}/inspect')
async def upload_inspect(id:str,store=Depends(get_store)):
    return await upload_operation(large_rasters.inspect_upload,store,id)

@router.post('/uploads/{id}/finalize',status_code=201)
async def upload_finalize(id:str,request:Request,store=Depends(get_store)):
    envelope=await upload_payload(request,UploadFinalize)
    return await upload_operation(large_rasters.finalize,store,id,envelope)

@router.delete('/uploads/{id}')
async def upload_cancel(id:str,store=Depends(get_store)):
    return await upload_operation(large_rasters.cancel,store,id)


@router.get('/imports/{resource_id}/{variant}')
def import_download(resource_id: str, variant: Literal['original','projected'], store=Depends(get_store)):
    from fastapi.responses import Response
    with store._connect() as conn:
        sql = 'SELECT projected FROM import_files WHERE id=?' if variant=='projected' else 'SELECT original FROM import_files WHERE id=?'
        row = conn.execute(sql,(resource_id,)).fetchone()
        if row and row[0]:
            name = 'copy.gpkg' if variant=='projected' else 'original.bin'
            return Response(row[0],media_type='application/octet-stream',
                            headers={'Content-Disposition':f'attachment; filename="{name}"'})
    raise HTTPException(404,'没有可下载的导入文件')
