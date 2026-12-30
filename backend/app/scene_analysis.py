"""Screening-level elevation analysis on a bounded, equal-area regional grid."""
import base64
from typing import Annotated, Literal
import numpy as np
from pyproj import Transformer
from rasterio.vrt import WarpedVRT
from rasterio.transform import from_bounds
from collections import deque

from .raster_core import opened,png
from .registry import ToolError
from .schemas import StrictModel
from .terrain_tiles import terrain_profile
from .terrain_tools import UNIT_METERS,UNIT_NAMES
from .scene_cache import display_handle,source_for_tile
from contextlib import ExitStack
from pydantic import Field

Point=tuple[Annotated[float,Field(ge=-180,le=180)],Annotated[float,Field(ge=-90,le=90)]]


Fraction=Annotated[float,Field(ge=0,le=1)]


class Analysis(StrictModel):
    baseline: float | None=Field(default=None,ge=-12000,le=12000)
    region: tuple[Fraction,Fraction,Fraction,Fraction] | None=None
    resource_version: str | None=None
    mode: Literal['viewshed','cut_fill','flood','sight']
    start: Point | None=None
    end: Point | None=None
    level: float=Field(default=0,ge=-12000,le=12000)
    observer: float=Field(default=1.7,ge=0,le=10000)
    target: float=Field(default=0,ge=0,le=10000)


def sight(profile,req):
    heights=profile['elevations']
    if None in heights:
        raise ToolError('路径包含空值，无法判断通视',422)
    line=np.linspace(heights[0]+req.observer,heights[-1]+req.target,len(heights))
    clearance=line[1:-1]-heights[1:-1]
    worst=int(np.argmin(clearance))+1
    return dict(visible=bool(clearance.min()>=0),clearance=float(clearance.min()),
                critical_point=profile['points'][worst],distance=profile['horizontal'])


def visibility(z,row,col,observer,target):
    y,x=np.indices(z.shape)
    steps=np.maximum(abs(y-row),abs(x-col))
    known=np.isfinite(z)
    visible=known.copy()
    origin=z[row,col]+observer
    for i in range(1,int(steps.max())):
        r,c=np.where((steps>i)&known)
        f=i/steps[r,c]
        sampled=z[np.rint(row+(r-row)*f).astype(int),np.rint(col+(c-col)*f).astype(int)]
        known[r,c]&=np.isfinite(sampled)
        visible[r,c]&=sampled<=origin+(z[r,c]+target-origin)*f
    return visible,known


def analyze(repo,pid,lid,req):
    if (req.baseline is not None and req.mode!='flood') or (req.region is not None and req.baseline is None):
        raise ToolError('选区统计需要提供淹没基线和目标水位',422)
    if req.mode=='sight':
        if not req.start or not req.end:
            raise ToolError('通视分析需要起点和终点',422)
        return sight(terrain_profile(repo,pid,lid,req.start,req.end),req)
    layer=next((l for l in repo.get_project(pid).layers if l.id==lid),None)
    if not layer:
        raise ToolError('找不到高程图层',404)
    if req.resource_version is not None and layer.resource.version != req.resource_version:
        raise ToolError('图层版本已变化，请刷新后重新计算',409)
    info=repo.resource_info(layer.resource,metadata_only=True)
    if info['kind']!='raster':
        raise ToolError('需要 DEM',422)
    item=repo.store.get_raster(info['descriptor']['id'])
    if not item:
        raise ToolError('DEM 不存在',404)
    desc,handle=item
    w,s,e,n=desc.bounds
    if e-w>10 or n-s>10:
        raise ToolError('请先裁剪至 10 度以内的区域',422)
    # Cylindrical equal area preserves cell area; resample the resulting mask for Mercator display.
    forward=Transformer.from_crs(4326,6933,always_xy=True)
    west,south=forward.transform(w,s)
    east,north=forward.transform(e,n)
    width,height=min(192,desc.width),min(192,desc.height)
    transform=from_bounds(west,south,east,north,width,height)
    area=abs(transform.a*transform.e)
    with opened(display_handle(handle,desc),allow_large=True) as ds,ExitStack() as stack:
        unit=(ds.units[0] or 'm').strip().lower()
        if ds.count!=1 or unit not in UNIT_NAMES:
            raise ToolError('需要长度单位的单波段 DEM',422)
        source=source_for_tile(ds,stack,min(transform.a,-transform.e))
        with WarpedVRT(source,src_crs=ds.crs,crs='EPSG:6933',transform=transform,
                       width=width,height=height,dtype='float64',nodata=np.nan,warp_mem_limit=16) as vrt:
            z=vrt.read(1,masked=True).filled(np.nan)
        z=(z*ds.scales[0]+ds.offsets[0])*UNIT_METERS[UNIT_NAMES[unit]]
    valid=np.isfinite(z)
    if not valid.any():
        raise ToolError('区域没有有效高程',422)
    rgba=np.zeros((height,width,4),dtype='uint8')
    metrics={'resource_version':layer.resource.version,'width':width,'height':height,'cell_m2':area}
    if req.start or req.mode=='viewshed':
        x,y=forward.transform(*(req.start or ((w+e)/2,(s+n)/2)))
        col,row=int(np.floor((x-west)/transform.a)),int(np.floor((y-north)/transform.e))
        if not (0<=col<width and 0<=row<height and valid[row,col]):
            raise ToolError('起点不在有效 DEM 内',422)
    if req.mode=='viewshed':
        visible,known=visibility(z,row,col,req.observer,req.target)
        rgba[visible]=[35,225,160,175]
        rgba[known&~visible]=[206,54,55,150]
        metrics.update(visible_m2=float(visible.sum()*area),blocked_m2=float((known&~visible).sum()*area))
    elif req.mode=='flood':
        def connected(level):
            wet=valid&(z<level)
            if not req.start:
                return wet
            if not wet[row,col]:
                raise ToolError('起点不低于水面，请提高水位或更换起点',422)
            seed=np.zeros_like(wet)
            seed[row,col]=True
            queue=deque([(row,col)])
            while queue:
                r,c=queue.popleft()
                for a,b in ((r+1,c),(r-1,c),(r,c+1),(r,c-1)):
                    if 0<=a<height and 0<=b<width and wet[a,b] and not seed[a,b]:
                        seed[a,b]=True
                        queue.append((a,b))
            return seed

        wet=connected(req.level)
        rgba[wet]=[10,131,246,205]
        if req.baseline is not None:
            if req.level<req.baseline:
                raise ToolError('目标水位不能低于基线',422)
            base=connected(req.baseline)
            # Region coordinates are normalized to this equal-area preview, not screen pixels.
            x0,y0,x1,y1=req.region or (0,0,1,1)
            y,x=np.indices(z.shape)
            region=((x+.5>=x0*width)&(x+.5<x1*width)&(y+.5>=y0*height)&(y+.5<y1*height))
            if not (valid&region).any():
                raise ToolError('选区内没有有效像元',422)
            tint=(z[valid]-z[valid].min())/max(float(np.ptp(z[valid])),1)
            rgba[valid,:3]=np.array([167,193,169])+tint[:,None]*[77,49,58]
            rgba[valid,3]=255
            rgba[base]=[31,93,168,255]
            rgba[wet&~base]=[14,206,200,255]
            wet=wet&region
            return dict(**metrics,bounds=desc.bounds,grid_crs='EPSG:6933',
                        valid_cells=int((region&valid).sum()),baseline_m2=float((base&region).sum()*area),
                        flooded_m2=float(wet.sum()*area),added_m2=float((wet&~base).sum()*area),
                        png=base64.b64encode(png(rgba)).decode())
        metrics.update(flooded_m2=float(wet.sum()*area),volume_m3=float((req.level-z[wet]).sum()*area))
    else:
        above=valid&(z>req.level)
        below=valid&(z<req.level)
        rgba[above]=[255,107,46,175]
        rgba[below]=[49,161,245,175]
        metrics.update(cut_m3=float((z[above]-req.level).sum()*area),fill_m3=float((req.level-z[below]).sum()*area))
    # MapLibre image sources interpolate in Mercator coordinates.
    merc=Transformer.from_crs(4326,3857,always_xy=True)
    top,bottom=merc.transform(w,n)[1],merc.transform(w,s)[1]
    ys=top+(bottom-top)*(np.arange(height)+.5)/height
    mapped=Transformer.from_crs(3857,6933,always_xy=True).transform(np.zeros(height),ys)[1]
    image=rgba[np.clip(np.floor((mapped-north)/transform.e).astype(int),0,height-1)]
    return dict(**metrics,bounds=desc.bounds,png=base64.b64encode(png(image)).decode())
