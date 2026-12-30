"""Lossless working copies for large TIFF strips. Never replace the upload."""
import os
from pathlib import Path
import shutil
import tempfile
import threading
import zlib

import numpy as np
import rasterio
from rasterio.shutil import copy as copy_raster
from rasterio.windows import Window

from .registry import ToolError

_LOCK = threading.Lock()
_MIB = 1024**2


def cache_path(path):
    return path.with_name(path.name + '.tiles')


def _rows(stream, offset, length, compressed, row_bytes, rows):
    """Bound both zlib input and output, including corrupt expansion streams."""
    stream.seek(offset)
    decoder = zlib.decompressobj() if compressed else None
    capacity = max(1, min(256, 4*_MIB // row_bytes)) * row_bytes
    remaining = row_bytes * rows
    pending = bytearray()
    chunk = b''
    while length or chunk:
        if not chunk:
            chunk = stream.read(min(65536, length))
            if not chunk:
                raise ValueError('truncated strip')
            length -= len(chunk)
        n = min(capacity, remaining+1) - len(pending)
        if decoder:
            pending.extend(decoder.decompress(chunk, n))
            if decoder.unused_data:
                raise ValueError('unexpected data after strip')
            chunk = decoder.unconsumed_tail
        else:
            pending.extend(chunk[:n])
            chunk = chunk[n:]
        if len(pending)>remaining:
            raise ValueError('decoded strip exceeds row count')
        if len(pending)==capacity or len(pending)==remaining and pending:
            remaining -= len(pending)
            yield pending
            pending = bytearray()
    if remaining or decoder and not decoder.eof:
        raise ValueError('incomplete TIFF strip')


def _stream_copy(ds, path, target, layout):
    dtype = np.dtype(layout['endian']+np.dtype(ds.dtypes[0]).str[1:])
    row_bytes = ds.width * dtype.itemsize
    if row_bytes>16*_MIB:
        raise ToolError('单行栅格数据超出可用内存，请检查文件宽度。',413)
    with path.open('rb') as stream, rasterio.open(target,'w',driver='GTiff',
            width=ds.width,height=ds.height,count=1,dtype=ds.dtypes[0],
            crs=ds.crs,transform=ds.transform,nodata=ds.nodata,tiled=True,
            blockxsize=256,blockysize=256,compress='deflate',bigtiff='IF_SAFER') as out:
        row=0
        for offset,size in layout['strips']:
            rows=min(layout['height'],ds.height-row)
            for data in _rows(stream,offset,size,layout['compressed'],row_bytes,rows):
                values=np.frombuffer(data,dtype=dtype).reshape(-1,ds.width)
                if layout['predictor']==2:
                    np.cumsum(values,axis=1,dtype=dtype.type,out=values)
                out.write(values.astype(ds.dtypes[0],copy=False),1,window=Window(0,row,ds.width,len(values)))
                row+=len(values)
        if row!=ds.height:
            raise ValueError('incomplete image')
        out.scales,out.offsets=ds.scales,ds.offsets
        out.descriptions,out.units=ds.descriptions,ds.units
        out.colorinterp=ds.colorinterp
        out.update_tags(**ds.tags())
        out.update_tags(1,**ds.tags(1))


def working_copy(path,layout):
    if not layout:
        return path
    target=cache_path(path)
    with _LOCK:
        if target.is_file() and target.stat().st_mtime_ns>=path.stat().st_mtime_ns:
            return target
        try:
            with tempfile.TemporaryDirectory(dir=path.parent) as folder, rasterio.Env(
                    GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',GDAL_VRT_ENABLE_PYTHON='NO',
                    GDAL_CACHEMAX=32*_MIB,GDAL_NUM_THREADS='1',GDAL_TIFF_INTERNAL_MASK=True):
                tmp=Path(folder)/'working.tif'
                with rasterio.open(path,driver='GTiff') as ds:
                    dtype=np.dtype(ds.dtypes[0])
                    size=ds.width*ds.height*ds.count*dtype.itemsize
                    if size>4*1024**3 or shutil.disk_usage(path.parent).free<size+128*_MIB:
                        raise ToolError('生成临时栅格副本的磁盘空间或处理预算不足。',413)
                    if (layout.get('strips') and dtype.kind in 'uif' and
                            (layout['predictor']==1 or dtype.kind in 'ui') and
                            dtype.itemsize*8==layout['bits'] and ds.count==1 and
                            ds.colorinterp[0].name=='gray' and
                            all(flag.name in ('nodata','all_valid') for flag in ds.mask_flag_enums[0])):
                        _stream_copy(ds,path,tmp,layout)
                    elif layout['bytes']<=256*_MIB:
                        # Other codecs require native whole-block decoding. Serialize
                        # those copies, and never hand an unbounded block to GDAL.
                        copy_raster(ds,tmp,driver='GTiff',tiled=True,blockxsize=256,
                                    blockysize=256,compress='deflate',bigtiff='IF_SAFER')
                    else:
                        raise ToolError('该 TIFF 编码需要一次解压的内存过大，无法安全读取。',413)
                    with rasterio.open(tmp) as check:
                        if (check.shape,check.dtypes,check.transform,check.crs)!=(ds.shape,ds.dtypes,ds.transform,ds.crs):
                            raise ValueError('inconsistent TIFF working copy')
                os.replace(tmp,target)
        except (OSError,ValueError,zlib.error,rasterio.errors.RasterioError) as error:
            raise ToolError('TIFF 数据块解码失败，请检查压缩数据是否完整。',422) from error
        return target
