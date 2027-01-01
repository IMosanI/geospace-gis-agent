"""Keep import bytes separate from the WGS84 analysis representation."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import rasterio
from rasterio.enums import ColorInterp, Resampling
from rasterio.warp import calculate_default_transform, reproject

from .band_roles import categorical_band_role, spectral_info
from .projection_api import projection_info
from .registry import ToolError


def target(request):
    try:
        return projection_info(request.target_crs)['code']
    except ValueError as exc:
        raise ToolError(str(exc), 422) from exc


def vector_copy(request, data):
    from .format_conversion import VectorExportRequest, export_vector
    crs = target(request)
    result = export_vector(data['collection'], VectorExportRequest(format='gpkg', target_crs=crs))
    data['descriptor'].provenance.update(projected_crs=crs, projected_format='gpkg')
    return result.data


def categorical_bands(ds, descriptor):
    """One-based class/QA bands for both projected imports and converted exports."""
    if getattr(descriptor, 'role', None) in ('mask', 'classification'):
        return set(ds.indexes)
    # Normalization can strip source tags. Prefer the stored identification;
    # direct raster uploads may have only the original TIFF metadata.
    spectral = descriptor.provenance.get('spectral') or spectral_info(ds)
    result = set(spectral.get('mask_indices', ()))
    result.update(i for i, color in enumerate(ds.colorinterp, 1)
                  if color in (ColorInterp.alpha, ColorInterp.palette))
    result.update(i for i in ds.indexes if categorical_band_role(
        descriptor, i, count=ds.count, band_name=ds.descriptions[i - 1] or ''
    ))
    return result


def warp(source, dest, original, request):
    import shutil
    dst = target(request)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_VRT_ENABLE_PYTHON='NO',
                      GDAL_CACHEMAX=16*1024*1024), rasterio.open(source, driver='GTiff') as ds:
        transform, width, height = calculate_default_transform(
            original.crs, dst, ds.width, ds.height, *ds.bounds, resolution=request.resolution)
        if min(width,height)<1 or max(width,height)>=2**31:
            raise ToolError('重投影网格超出可支持的 GeoTIFF 尺寸，请检查坐标单位。',413)
        if (not str(dest).startswith('/vsimem/') and
                width*height*ds.count*8 + 128*1024**2 > shutil.disk_usage(Path(dest).parent).free):
            raise ToolError('重投影临时文件所需磁盘空间不足。',507)
        palette = ColorInterp.palette in ds.colorinterp
        if palette and request.resampling not in (None, 'nearest'):
            raise ToolError('调色板数据请使用最邻近重采样。',422)
        categorical = categorical_bands(ds, original)
        science = Resampling[request.resampling or 'bilinear']
        methods = [Resampling.nearest if i in categorical else science for i in ds.indexes]
        dtype = ds.dtypes[0] if palette else 'float64'
        nodata = ds.nodata if palette else float('nan')
        with rasterio.open(dest,'w',driver='GTiff',width=width,height=height,count=ds.count,
                           transform=transform,crs=dst,tiled=True,compress='deflate',BIGTIFF='IF_SAFER',dtype=dtype,nodata=nodata) as out:
            for i, method in zip(ds.indexes, methods):
                reproject(rasterio.band(ds,i),rasterio.band(out,i),src_crs=original.crs,
                          src_transform=ds.transform,dst_crs=dst,dst_transform=transform,
                          src_nodata=ds.nodatavals[i-1],dst_nodata=nodata,
                          resampling=method,warp_mem_limit=32)
                if ds.descriptions[i-1]:
                    out.set_band_description(i,ds.descriptions[i-1])
                if ds.units[i-1]:
                    out.set_band_unit(i,ds.units[i-1])
                out.update_tags(i, GEOSPACE_SOURCE_DTYPE=ds.tags(i).get('GEOSPACE_SOURCE_DTYPE',ds.dtypes[i-1]))
            if palette and ds.nodata is None:
                from rasterio.vrt import WarpedVRT
                with WarpedVRT(ds,src_crs=original.crs,crs=dst,transform=transform,width=width,height=height,add_alpha=True) as vrt:
                    for _,window in out.block_windows(1):
                        out.write_mask(vrt.read(vrt.count,window=window),window=window)
            out.scales, out.offsets = ds.scales, ds.offsets
            out.colorinterp = ds.colorinterp
            if spectral_info(ds).get('continuous_semantics') == 'interpolated_binary_fraction':
                out.update_tags(**{k:ds.tags()[k] for k in
                    ('GEOSPACE_SEMANTICS', 'GEOSPACE_RESAMPLING', 'GEOSPACE_SOURCE_ROLE')})
            if palette:
                out.write_colormap(1,ds.colormap(1))
    return [method.name for method in methods]


def converted_raster(store, request, descriptor, source, upload_id=None, original_bytes=None):
    import json
    from .large_rasters import describe_path
    root = store.path.parent / 'uploads'
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root) as tmp:
        if isinstance(source, bytes):
            path = Path(tmp)/'source.tif'
            path.write_bytes(source)
        else:
            path = source
        dest = Path(tmp)/'converted.tif'
        try:
            from .large_rasters import checked_managed_tiff
            read_path=checked_managed_tiff(path) if descriptor.provenance.get('auto_tiled') else path
            methods = warp(read_path,dest,descriptor,request)
            with dest.open('rb') as stream:
                digest = hashlib.file_digest(stream,'sha256').hexdigest()
            options = request.model_copy(update={'source_crs':None,'override_source_crs':False})
            result = describe_path(dest,descriptor.provenance['filename'],options,digest)
        except ToolError:
            raise
        except (ValueError, rasterio.errors.RasterioError, OverflowError) as exc:
            raise ToolError('重投影失败，请核对源坐标系、转换范围和目标分辨率。',422) from exc
        result.provenance.update(original_id=descriptor.id, original_crs=descriptor.crs,
                                 original_managed=bool(upload_id),
                                 spectral=descriptor.provenance['spectral'],
                                 resampling=methods[0] if len(set(methods)) == 1 else 'mixed',
                                 resampling_by_band=methods,
                                 normalization='reprojected copy',storage='managed_projected_tiff')
        response = dict(kind='raster',descriptor=result.model_dump(mode='json'),
                        resource=dict(kind='raster',id=result.id,version=result.version),
                        original=dict(kind='raster',id=descriptor.id,version=descriptor.version))
        try:
            if upload_id:
                store.save_managed_raster(descriptor,source,None,None,keep_staged=True)
            else:
                store.save_raster(descriptor,source,original=original_bytes)
        except Exception as exc:
            raise ToolError('GIS resource storage unavailable',503) from exc
        # Move staging within the same filesystem, preserving the original on a failed retry.
        staged = root / (result.id+'.tif')
        dest.replace(staged)
        try:
            store.save_managed_raster(result,staged,upload_id,json.dumps(response,ensure_ascii=False))
        except Exception as exc:
            raise ToolError('GIS resource storage unavailable',503) from exc
        finally:
            staged.unlink(missing_ok=True)
        if upload_id:
            source.unlink(missing_ok=True)
        return response
