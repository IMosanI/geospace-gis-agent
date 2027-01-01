"""Managed original TIFFs and bounded, resumable upload staging."""
import base64
import binascii
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import math
import mmap
import os
from pathlib import Path
import re
import shutil
import threading
import time
from uuid import uuid4

import numpy as np
from .band_roles import spectral_info
from .tiff_working_copy import cache_path, working_copy
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import transform_bounds

from .registry import ToolError
from .resource_models import RasterDescriptor, RasterBand

# Offsets are JSON numbers shared with browsers and Node.
MAX_SAFE_OFFSET = (1 << 53) - 1
DISK_RESERVE = 128 * 1024**2
MAX_CHUNK_BYTES = 4 * 1024 * 1024
UPLOAD_TTL = 24 * 60 * 60
_LOCKS = tuple(threading.RLock() for _ in range(64))


@dataclass(frozen=True)
class ManagedRasterFile:
    path: Path
    byte_size: int
    effective_crs: str


def session_lock(store, id):
    return _LOCKS[hash((str(store.path.resolve()), id)) % len(_LOCKS)]


def upload_path(store, id):
    if not re.fullmatch(r'[0-9a-f]{32}', id):
        raise ToolError('upload not found', 404)
    root = store.path.parent / 'uploads'
    root.mkdir(exist_ok=True)
    return root / (id + '.part')


def required_session(store, id):
    upload_path(store, id)
    with store._connect() as connection:
        row = connection.execute('SELECT filename,size,received,created_at,expected_sha256,result FROM file_uploads WHERE id=?', (id,)).fetchone()
    if row is None:
        raise ToolError('upload not found or expired', 404)
    return dict(zip(('filename','size','received','created_at','expected_sha256','result'), row))


def start(store, request):
    name = request.filename
    if name != Path(name).name or any(c in name for c in ('/', chr(92), ':', chr(0))) or any(ord(c) < 32 for c in name):
        raise ToolError('filename must be a plain file name')
    if Path(name).suffix.lower() not in {'.tif','.tiff'}:
        raise ToolError('large-file uploads support TIFF/GeoTIFF only')
    with store._connect() as connection:
        expired = connection.execute('SELECT id FROM file_uploads WHERE created_at<?', (time.time()-UPLOAD_TTL,)).fetchall()
    for row in expired:
        with session_lock(store,row[0]):
            with store._connect() as connection:
                connection.execute('BEGIN IMMEDIATE')
                current = connection.execute('SELECT created_at FROM file_uploads WHERE id=?', (row[0],)).fetchone()
                if current is None or current[0] >= time.time()-UPLOAD_TTL:
                    continue
                cache_path(upload_path(store,row[0])).unlink(missing_ok=True)
                upload_path(store,row[0]).unlink(missing_ok=True)
                connection.execute('DELETE FROM file_uploads WHERE id=?',(row[0],))
    upload_root = store.path.parent / 'uploads'
    if upload_root.exists():
        for candidate in upload_root.glob('*.part'):
            if not re.fullmatch(r'[0-9a-f]{32}', candidate.stem):
                continue
            with session_lock(store,candidate.stem):
                with store._connect() as connection:
                    connection.execute('BEGIN IMMEDIATE')
                    registered = connection.execute('SELECT 1 FROM file_uploads WHERE id=?', (candidate.stem,)).fetchone()
                    try:
                        old = time.time()-candidate.stat().st_mtime>UPLOAD_TTL
                    except FileNotFoundError:
                        continue
                    if registered is None and old:
                        cache_path(candidate).unlink(missing_ok=True)
                        candidate.unlink()
    managed_root = store.path.parent / 'rasters'
    if managed_root.exists():
        for candidate in managed_root.glob('*.tif'):
            with store._connect() as connection:
                connection.execute('BEGIN IMMEDIATE')
                registered = connection.execute('SELECT 1 FROM managed_rasters WHERE id=?',(candidate.stem,)).fetchone()
                try:
                    old = time.time()-candidate.stat().st_mtime>UPLOAD_TTL
                except FileNotFoundError:
                    continue
                if registered is None and old:
                    cache_path(candidate).unlink(missing_ok=True)
                    candidate.unlink(missing_ok=True)
    id = uuid4().hex
    with store._connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        active = connection.execute('SELECT COUNT(*) FROM file_uploads WHERE result IS NULL').fetchone()[0]
        if active >= 4:
            raise ToolError('too many unfinished uploads; cancel a previous upload first', 429)
        pending = connection.execute('SELECT coalesce(sum(size-received),0) FROM file_uploads WHERE result IS NULL').fetchone()[0]
        if request.size + pending + DISK_RESERVE > shutil.disk_usage(store.path.parent).free:
            raise ToolError('暂存空间不足，请释放磁盘空间或取消未完成的上传。', 507)
        path = upload_path(store, id)
        path.touch(exist_ok=False)
        try:
            connection.execute('INSERT INTO file_uploads VALUES (?,?,?,?,?,?,?)', (id,name,request.size,0,time.time(),request.sha256,None))
        except Exception:
            path.unlink(missing_ok=True)
            raise
    return {'id':id, 'offset':0, 'chunk_size':MAX_CHUNK_BYTES, 'size':request.size}


def append(store, id, request):
    with session_lock(store,id):
        row = required_session(store,id)
        if row['result'] is not None:
            raise ToolError('upload is already finalized',409)
        if len(request.content_base64) > (MAX_CHUNK_BYTES+2)//3*4:
            raise ToolError('upload chunk exceeds 4 MiB',413)
        try:
            chunk=base64.b64decode(request.content_base64,validate=True)
        except (ValueError,binascii.Error) as error:
            raise ToolError('chunk content must be valid base64') from error
        if not chunk or len(chunk)>MAX_CHUNK_BYTES:
            raise ToolError('empty or oversized upload chunk',413)
        offset=request.offset
        if offset+len(chunk)>row['size']:
            raise ToolError('chunk exceeds declared file size',413)
        path=upload_path(store,id)
        if offset<row['received']:
            if offset+len(chunk)>row['received']:
                raise ToolError('chunk overlaps an uncommitted offset',409)
            with path.open('rb') as stream:
                stream.seek(offset)
                if stream.read(len(chunk)) != chunk:
                    raise ToolError('retry content differs from the accepted chunk',409)
            return {'id':id,'offset':row['received'],'size':row['size']}
        if offset!=row['received']:
            raise ToolError('upload offset must match the next sequential offset',409)
        if offset==0 and chunk[:4] not in (b'II*\x00',b'MM\x00*',b'II+\x00',b'MM\x00+'):
            raise ToolError('upload must contain actual TIFF bytes')
        if shutil.disk_usage(path.parent).free < len(chunk) + DISK_RESERVE:
            raise ToolError('磁盘空间不足，无法继续写入栅格。', 507)
        with path.open('r+b') as stream:
            # Recover a write interrupted before its SQLite offset was committed.
            stream.truncate(offset)
            stream.seek(offset)
            stream.write(chunk)
            stream.flush()
            os.fsync(stream.fileno())
        received=offset+len(chunk)
        with store._connect() as connection:
            connection.execute('UPDATE file_uploads SET received=?,created_at=? WHERE id=?',(received,time.time(),id))
        return {'id':id,'offset':received,'size':row['size']}


def checked_managed_tiff(path):
    from .raster_core import checked_tiff_blocks
    size=path.stat().st_size
    if size<8:
        raise ToolError('TIFF header is incomplete',422)
    with path.open('rb') as stream:
        signature=stream.read(4)
        if signature not in (b'II*\x00',b'MM\x00*',b'II+\x00',b'MM\x00+'):
            raise ToolError('upload must contain actual TIFF bytes')
        with mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as mapped:
            try:
                layout={}
                checked_tiff_blocks(mapped,limit_pixels=False,working_layout=layout)
            except ValueError as error:
                raise ToolError(str(error)) from error

    return working_copy(path, layout)


def inspect_path(path, filename):
    from .file_resources import display_crs, finite_bounds
    from .raster_core import MAX_BANDS
    read_path=checked_managed_tiff(path)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',GDAL_VRT_ENABLE_PYTHON='NO',GDAL_CACHEMAX=16*1024*1024):
        with rasterio.open(read_path,driver='GTiff') as ds:
            if ds.driver!='GTiff' or not 1<=ds.count<=MAX_BANDS or any(np.dtype(t).kind not in 'uif' for t in ds.dtypes):
                raise ToolError('TIFF requires supported real numeric raster bands')
            return {'kind':'raster','managed':True,'spectral':spectral_info(ds,filename,True),'filename':filename,'width':ds.width,'height':ds.height,'count':ds.count,
                    'crs':display_crs(ds.crs.to_string()) if ds.crs else None,'driver':ds.driver,'byte_size':path.stat().st_size,
                    'source_bounds':finite_bounds(ds.bounds),'auto_tiled':read_path!=path}


def inspect_upload(store,id):
    with session_lock(store,id):
        row=required_session(store,id)
        if row['received']!=row['size']:
            raise ToolError('upload is incomplete',409)
        if row['result'] is not None:
            raise ToolError('upload is already finalized',409)
        return inspect_path(upload_path(store,id),row['filename'])


def describe_path(path, filename, request, source_hash):
    from .file_resources import resolve_crs
    from .raster_core import MAX_PIXELS,MAX_CELLS,MAX_RASTER_BYTES,stats
    if request.name is not None and not request.name.strip():
        raise ToolError('raster name must have 1..200 characters')
    read_path=checked_managed_tiff(path)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',GDAL_VRT_ENABLE_PYTHON='NO',GDAL_CACHEMAX=16*1024*1024):
        with rasterio.open(read_path,driver='GTiff') as ds:
            actual=ds.crs.to_string() if ds.crs else None
            crs=resolve_crs(actual,request.source_crs,request.override_source_crs)
            if any(np.dtype(t).kind not in 'uif' for t in ds.dtypes):
                raise ToolError('only real numeric raster bands are supported')
            if not all(math.isfinite(x) for x in tuple(ds.transform)[:6]) or ds.transform.a*ds.transform.e-ds.transform.b*ds.transform.d==0:
                raise ToolError('invalid geotransform')
            bounds=transform_bounds(crs,'EPSG:4326',*ds.bounds,densify_pts=21)
            w,s,e,n=bounds
            if not all(math.isfinite(v) for v in bounds) or not -180<=w<e<=180 or not -85<=s<n<=85:
                raise ToolError('raster extent must fit ordinary WGS84 map bounds, without antimeridian/poles')
            sample_height=min(512,ds.height);sample_width=min(512,ds.width)
            bands=[]
            for index in range(1,ds.count+1):
                raw=ds.read(index,out_shape=(sample_height,sample_width),masked=True,resampling=Resampling.nearest).astype('float64')
                scale=ds.scales[index-1];offset=ds.offsets[index-1]
                if not math.isfinite(scale) or not math.isfinite(offset):
                    raise ToolError('nonfinite band calibration')
                values=raw.data*scale+offset
                valid=~np.ma.getmaskarray(raw)&np.isfinite(values)
                sampled=stats(values,valid);sampled['valid_count']=-1
                nodata=ds.nodatavals[index-1]
                if nodata is not None and math.isinf(nodata):
                    raise ToolError('infinite nodata is unsupported')
                bands.append(RasterBand(index=index,name=(ds.descriptions[index-1] or 'Band '+str(index))[:128],dtype=ds.dtypes[index-1],
                    nodata=None if nodata is None or math.isnan(nodata) else nodata,nodata_is_nan=nodata is not None and math.isnan(nodata),
                    scale=scale,offset=offset,unit=ds.units[index-1],**sampled))
            size=path.stat().st_size
            provenance={'kind':'uploaded_file','filename':filename,'source_sha256':source_hash,'source_crs':crs.to_string(),
                        'spectral':spectral_info(ds,filename),'declared_source_crs':actual,'storage':'managed_original_tiff','normalization':'none; original pixels retained',
                        'band_statistics':'sampled; 64-bit integer display/statistics may be approximate; valid_count=-1 means full count is unknown',
                        'statistics_sample_shape':[sample_height,sample_width],
                        'full_resolution_analysis_supported':True,
                        'full_array_conversion_supported':ds.width*ds.height<=MAX_PIXELS and ds.width*ds.height*ds.count<=MAX_CELLS and size<=MAX_RASTER_BYTES}
            if read_path!=path: provenance['auto_tiled']=True
            if request.override_source_crs: provenance['source_crs_override']=True
            return RasterDescriptor(id=str(uuid4()),name=(request.name or Path(filename).stem).strip(),version='sha256:'+source_hash,
                created_at=datetime.now(timezone.utc),width=ds.width,height=ds.height,count=ds.count,crs=crs.to_string(),
                transform=list(tuple(ds.transform)[:6]),bounds=bounds,byte_size=size,bands=bands,provenance=provenance)


def finalize(store,id,request):
    import json
    with session_lock(store,id):
        row=required_session(store,id)
        if row['result'] is not None:
            return json.loads(row['result'])
        if row['received']!=row['size']:
            raise ToolError('upload is incomplete',409)
        path=upload_path(store,id)
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            while chunk:=stream.read(MAX_CHUNK_BYTES): digest.update(chunk)
        source_hash=digest.hexdigest()
        if row['expected_sha256'] and source_hash!=row['expected_sha256']:
            raise ToolError('uploaded TIFF checksum does not match the expected SHA-256')
        descriptor=describe_path(path,row['filename'],request,source_hash)
        if request.target_crs:
            from .import_projection import converted_raster
            result=converted_raster(store,request,descriptor,path,id)
            cache_path(path).unlink(missing_ok=True)
            return result
        result={'kind':'raster','descriptor':descriptor.model_dump(mode='json'),'resource':{'kind':'raster','id':descriptor.id,'version':descriptor.version}}
        store.save_managed_raster(descriptor,path,id,json.dumps(result,ensure_ascii=False))
        if descriptor.provenance.get('auto_tiled'):
            cached=cache_path(path)
            try:
                os.utime(cached,None)
                cached.replace(cache_path(store.path.parent/'rasters'/(descriptor.id+'.tif')))
            except OSError:
                # The original is committed; a missing cache is regenerated on read.
                cached.unlink(missing_ok=True)
        return result


def cancel(store,id):
    with session_lock(store,id):
        row=required_session(store,id)
        if row['result'] is not None:
            return {'id':id,'cancelled':False,'finalized':True}
        cache_path(upload_path(store,id)).unlink(missing_ok=True)
        upload_path(store,id).unlink(missing_ok=True)
        with store._connect() as connection:
            connection.execute('DELETE FROM file_uploads WHERE id=?',(id,))
        return {'id':id,'cancelled':True}


def export_geotiff(blob):
    """Preserve pixels, overviews and masks. Only edit the CRS of a private copy."""
    import shutil
    import tempfile
    from fastapi.responses import FileResponse
    from starlette.background import BackgroundTask

    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_PAM_ENABLED='NO'):
        with rasterio.open(blob.path, driver='GTiff') as src:
            effective = rasterio.crs.CRS.from_user_input(blob.effective_crs)
            if src.crs == effective:
                return FileResponse(blob.path, media_type='image/tiff', filename='geospace-raster.tif')
        work = tempfile.TemporaryDirectory(prefix='geospace-crs-')
        try:
            path = Path(work.name) / 'georeferenced.tif'
            shutil.copyfile(blob.path, path)
            with rasterio.open(path, 'r+', driver='GTiff', IGNORE_COG_LAYOUT_BREAK='YES') as dst:
                dst.crs = effective
            with rasterio.open(path, driver='GTiff') as check:
                if check.crs != effective:
                    raise ToolError('坐标系写入失败，请下载原件检查源文件')
            return FileResponse(path, media_type='image/tiff', filename=path.name,
                                background=BackgroundTask(work.cleanup))
        except Exception:
            work.cleanup()
            raise
