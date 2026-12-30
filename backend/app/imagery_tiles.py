"""Read only the requested Web Mercator tile, sharing a global display range."""
from contextlib import ExitStack
from threading import Lock

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT

from .raster_core import opened, png
from .raster_display import PALETTES, indexed_rgba, palette_rgb, source_display, source_dtype, validate_display
from .registry import ToolError
from .terrain_tiles import HALF_WORLD, TILE_SIZE
from .workspace_store import version

_ranges = {}
_lock = Lock()


def display_info(ds, descriptor, requested, key):
    original, palette, alpha = source_display(ds,descriptor.role,(descriptor.provenance or {}).get('spectral'))
    display = requested or original
    if display!=original:
        palette,alpha = None,None
    validate_display(display,ds.count)
    bands = [display.band] if display.mode=='single' else [display.red,display.green,display.blue]
    with _lock:
        limits = _ranges.get(key)
        if limits is None:
            limits = []
            for i in bands:
                if display.stretch=='manual':
                    limits.append((display.minimum,display.maximum))
                    continue
                a = ds.read(i,out_shape=(min(ds.height,512),min(ds.width,512)),masked=True).compressed()
                a = a.astype(float)*ds.scales[i-1]+ds.offsets[i-1]
                a = a[np.isfinite(a)]
                pair = np.percentile(a,[2,98] if display.stretch=='percentile' else [0,100]) if a.size else (0,1)
                limits.append(tuple(map(float,pair)))
            if len(_ranges)>=128:
                _ranges.pop(next(iter(_ranges)))
            _ranges[key]=limits
    return display,bands,limits,palette,alpha


def render(handle, descriptor, requested, key, xyz=None):
    with opened(handle,allow_large=True) as ds, ExitStack() as stack:
        display,bands,limits,palette,alpha=display_info(ds,descriptor,requested,key)
        if xyz is None:
            legend=None
            if display.mode=='single' and not palette:
                legend=dict(minimum=limits[0][0],maximum=limits[0][1],gamma=display.gamma,colors=PALETTES[display.palette])
            return dict(key=key,raster_legend=legend)
        z,x,y=xyz
        if not 0<=z<=22 or not (0<=x<2**z and 0<=y<2**z):
            raise ToolError('瓦片坐标无效',422)
        span=2*HALF_WORLD/2**z
        grid=from_origin(-HALF_WORLD+x*span,HALF_WORLD-y*span,span/TILE_SIZE,span/TILE_SIZE)
        from .scene_cache import source_for_tile
        source=source_for_tile(ds,stack,span/TILE_SIZE)
        with WarpedVRT(source,src_crs=ds.crs,crs='EPSG:3857',transform=grid,width=TILE_SIZE,height=TILE_SIZE,
                       dtype='float64',nodata=np.nan,resampling=Resampling.nearest,warp_mem_limit=16) as vrt:
            raw=vrt.read(bands+([alpha] if alpha else []),masked=True).filled(np.nan)
        valid=np.all(np.isfinite(raw),axis=0)
        if palette:
            rgba=indexed_rgba(raw[0],valid,palette)
        else:
            channels=[]
            for values,i,(low,high) in zip(raw,bands,limits):
                values=values*ds.scales[i-1]+ds.offsets[i-1]
                valid &= np.isfinite(values)
                normalized=np.clip((values-low)/(high-low),0,1) if high>low else np.full_like(values,.5)
                channels.append(np.where(valid,normalized**(1/display.gamma),0))
            rgb=palette_rgb(channels[0],display.palette) if len(bands)==1 else np.rint(np.stack(channels,-1)*255).astype('uint8')
            rgba=np.dstack((rgb,valid.astype('uint8')*255))
        if alpha:
            dtype=np.dtype(source_dtype(ds,alpha))
            maximum=np.iinfo(dtype).max if np.issubdtype(dtype,np.integer) else 1
            rgba[:,:,3]=np.rint(rgba[:,:,3]*np.clip(np.where(valid,raw[-1],0)/maximum,0,1))
        rgba[~valid]=0
        return png(rgba)


def project_image(repo, project_id, layer_id, pane=None, expected=None, xyz=None):
    p=repo.get_project(project_id)
    layer=next((l for l in p.layers if l.id==layer_id),None)
    if not layer:
        raise ToolError('图层不存在',404)
    style=layer.style
    if pane:
        frame=next((q for q in p.workspace.panes if q.id==pane),None) if p.workspace else None
        row=next((r for r in frame.layers if r.layer_id==layer_id),None) if frame else None
        if not row:
            raise ToolError('图面未引用此图层',404)
        style=row.style_override or style
    info=repo.resource_info(layer.resource,metadata_only=True)
    if info['kind']!='raster':
        raise ToolError('仅支持栅格',422)
    rid=info['descriptor']['id']
    key=version([rid,layer.resource.model_dump(mode='json'),style.raster.model_dump(mode='json') if style.raster else None])
    if expected and key!=expected:
        raise ToolError('影像样式已改变',409)
    item=repo.store.get_raster(rid)
    if not item:
        raise ToolError('栅格不存在',404)
    try:
        from .scene_cache import display_handle
        return render(display_handle(item[1],item[0]),item[0],style.raster,key,xyz)
    except ValueError as exc:
        raise ToolError(str(exc),422) from exc
