"""Bounded binary transport for portable project layer snapshots."""
import hashlib
import re
import sqlite3
import tempfile
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from . import project_packages
from .registry import ToolError
from .workspace_api import Repo

router = APIRouter(tags=['GIS project packages'])


async def operation(function, *args):
    try:
        return await run_in_threadpool(function, *args)
    except ToolError as error:
        raise HTTPException(error.status_code, str(error)) from None
    except sqlite3.Error:
        raise HTTPException(503, '工程包存储暂时不可用，请重试') from None
    except (ValueError, OSError):
        raise HTTPException(422, '工程包资源不可用，请检查文件及存储空间') from None


@router.get('/v1/projects/{project_id}/package')
async def export_project(
    project_id: str,
    repo: Repo,
    format: Literal['geospace', 'qgis', 'arcgis', 'research'] = Query(default='geospace'),
    task_id: str | None = Query(default=None,pattern='^[A-Za-z0-9-]{1,128}$'),
    model_id: str | None = Query(default=None,pattern='^[A-Za-z0-9-]{1,128}$'),
    include_inputs: bool = Query(default=False),
    model_revision: int | None = Query(default=None, ge=1, le=9007199254740991),
    input_digest: str | None = Query(default=None, pattern=r'^[0-9a-f]{64}$'),
):
    if ((format == 'research') != (bool(task_id) ^ bool(model_id))
            or task_id and model_id or include_inputs and not model_id
            or bool(model_id) != (model_revision is not None)
            or bool(model_id) != (input_digest is not None)):
        raise HTTPException(422, '研究包需要指定一个原始 Otsu 任务或已保存模型')
    if format == 'research':
        package = await operation(project_packages.export_package, repo, project_id, task_id, model_id, include_inputs, model_revision, input_digest)
        ext = '.research.geospace.zip'
        ascii_name = 'GIS.research.geospace.zip'
    elif format == 'qgis':
        from .qgis_projects import export_qgis_package
        package = await operation(export_qgis_package, repo, project_id)
        ext = '.qgis.zip'
        ascii_name = 'GIS.qgis.zip'
    elif format == 'arcgis':
        from .arcgis_projects import export_arcgis_package
        package = await operation(export_arcgis_package, repo, project_id)
        ext = '.arcgis.zip'
        ascii_name = 'GIS.arcgis.zip'
    else:
        package = await operation(project_packages.export_package, repo, project_id)
        ext = '.geospace.zip'
        ascii_name = 'GIS.geospace.zip'

    async def chunks():
        try:
            while chunk := await run_in_threadpool(package.stream.read, project_packages.CHUNK_BYTES):
                yield chunk
        finally:
            package.stream.close()

    filename = package.name + ext
    return StreamingResponse(chunks(), media_type='application/zip', headers={
        'Content-Length':str(package.size), 'Cache-Control':'no-store',
        'Content-Disposition':f"attachment; filename={ascii_name}; filename*=UTF-8''"+quote(filename,safe='')})


@router.post('/v1/project-packages/import', status_code=201)
async def import_project(request: Request, repo: Repo, name: str | None = Query(default=None,min_length=1,max_length=200)):
    key = request.headers.get('x-geospace-request-key', '')
    if not re.fullmatch(r'[A-Za-z0-9-]{1,128}', key):
        raise HTTPException(422, '工程包导入需要有效的重试标识')
    if request.headers.get('content-type','').split(';')[0].lower() not in ('application/zip','application/octet-stream'):
        raise HTTPException(415, '请选择ZIP工程包')
    length = request.headers.get('content-length')
    if length is not None and (not re.fullmatch(r'[0-9]+',length) or int(length) > project_packages.MAX_PACKAGE_BYTES):
        raise HTTPException(413, '工程包超过2GiB或大小声明无效')
    if name is not None:
        name = name.strip()
        if not name:
            raise HTTPException(422, '新工程名称不能为空白')
    total, digest = 0, hashlib.sha256()
    with tempfile.TemporaryFile(mode='w+b', dir=repo.store.path.parent) as stream:
        async for chunk in request.stream():
            total += len(chunk)
            if total > project_packages.MAX_PACKAGE_BYTES:
                raise HTTPException(413, '工程包超过2GiB')
            digest.update(chunk)
            await run_in_threadpool(stream.write, chunk)
        stream.seek(0)
        return await operation(project_packages.import_package, repo, stream, digest.hexdigest(), key, name)


@router.post('/v1/project-packages/legacy', status_code=201)
async def import_legacy_project(request: Request, repo: Repo):
    from .legacy_projects import LegacyImport, import_legacy
    import json
    from pydantic import ValidationError
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>2*1024*1024:
            raise HTTPException(413,'旧CCB工程JSON超过2MiB')
        body.extend(chunk)
    try:
        payload=LegacyImport.model_validate(json.loads(body))
    except (ValueError,UnicodeDecodeError,ValidationError):
        raise HTTPException(422,'旧CCB工程JSON无效') from None
    return await operation(import_legacy,repo,payload)


@router.post('/v1/project-packages/qgis', status_code=201)
async def import_qgis_project(request: Request, repo: Repo):
    from .qgis_projects import MAX_QGS_BYTES, QgisImport, import_qgis_xml
    import json
    from pydantic import ValidationError
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_QGS_BYTES + 64 * 1024:
            raise HTTPException(413, 'QGIS 工程 XML 超过 8 MiB')
        body.extend(chunk)
    try:
        payload = QgisImport.model_validate(json.loads(body))
    except (ValueError, UnicodeDecodeError, ValidationError):
        raise HTTPException(422, 'QGIS 工程请求无效') from None
    return await operation(import_qgis_xml, repo, payload)


@router.post('/v1/project-packages/arcgis', status_code=201)
async def import_arcgis_project(request: Request, repo: Repo):
    from .arcgis_projects import ArcgisMapxImport, MAX_MAPX_BYTES, import_arcgis_mapx
    import json
    from pydantic import ValidationError
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_MAPX_BYTES + 64 * 1024:
            raise HTTPException(413, 'ArcGIS Pro .mapx 文件超过 8 MiB')
        body.extend(chunk)
    try:
        payload = ArcgisMapxImport.model_validate(json.loads(body))
    except (ValueError, UnicodeDecodeError, ValidationError):
        raise HTTPException(422, 'ArcGIS Pro 工程请求无效') from None
    return await operation(import_arcgis_mapx, repo, payload)
