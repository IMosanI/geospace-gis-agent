"""Disposable local display pyramids. Never replace or export the source."""
import logging
import os
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import rasterio
from rasterio.shutil import copy as copy_raster

from .large_rasters import ManagedRasterFile
from .raster_core import opened

_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scene-cog")
_lock = threading.Lock()
_pending = set()
_skip = set()


def build(handle, target):
    target = Path(target)
    with opened(handle, allow_large=True) as ds:
        estimate = ds.width * ds.height * ds.count * 8
        if ds.overviews(1) and ds.profile.get('tiled'):
            return False
        if estimate > 8 * 1024**3 or shutil.disk_usage(handle.path.parent).free < estimate*2 + 1024**3:
            return False
        target.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            tmp = Path(folder)/'pyramid.tif'
            with rasterio.Env(GDAL_CACHEMAX=64*1024**2, GDAL_NUM_THREADS='1'):
                copy_raster(ds.name, tmp, driver='COG', BLOCKSIZE=256, COMPRESS='ZSTD', LEVEL=4, PREDICTOR='YES',
                            RESAMPLING='NEAREST', BIGTIFF='IF_SAFER', NUM_THREADS='1')
            if tmp.stat().st_size > 1024**3:
                return False
            with opened(replace(handle,path=tmp,byte_size=tmp.stat().st_size),allow_large=True) as test:
                if not test.overviews(1) or test.shape!=ds.shape or not test.transform.almost_equals(ds.transform):
                    return False
            os.replace(tmp,target)
    return True


def _prepare(handle,target):
    try:
        if build(handle,target):
            return
    except Exception:
        logging.getLogger(__name__).warning("Display pyramid failed, using original",exc_info=True)
    finally:
        with _lock:
            _pending.discard(target)
            if not target.exists():
                _skip.add(target)


def display_handle(handle,descriptor):
    if not isinstance(handle,ManagedRasterFile) or max(descriptor.width,descriptor.height)<=512:
        return handle
    target=handle.path.parent/'scene-cache'/(handle.path.stem+'.cog.tif')
    if target.is_file() and target.stat().st_mtime_ns>=handle.path.stat().st_mtime_ns:
        return replace(handle,path=target,byte_size=target.stat().st_size)
    with _lock:
        if target not in _pending and target not in _skip and len(_pending)<8:
            _pending.add(target)
            _worker.submit(_prepare,handle,target)
    return handle


def source_for_tile(ds,stack,resolution):
    """WarpedVRT with a fixed transform does not automatically pick a source IFD."""
    from rasterio.warp import transform_bounds
    source = ds if isinstance(ds,rasterio.io.DatasetReaderBase) else stack.enter_context(rasterio.open(ds.name))
    levels=source.overviews(1)
    if levels:
        w,s,e,n=transform_bounds(ds.crs,'EPSG:3857',*ds.bounds)
        pixel=max(abs(e-w)/ds.width,abs(n-s)/ds.height)
        usable=[i for i,factor in enumerate(levels) if factor*pixel<=resolution*1.01]
        if usable:
            try:
                return stack.enter_context(rasterio.open(ds.name,driver='GTiff',overview_level=usable[-1]))
            except rasterio.errors.RasterioError:
                pass
    return source
