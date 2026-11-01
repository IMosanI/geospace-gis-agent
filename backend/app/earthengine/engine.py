"""Bounded read-only cloud queries and NDVI on the original Sentinel-2 grid."""
import importlib.util
import os
from pathlib import Path
import sys
import threading
import math
from urllib.parse import urlsplit
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.warp import transform_bounds
from ..registry import ToolError
from .models import COLLECTION

MAX_PIXELS=262144
NODATA=-9999.0
CLASSES=[4,5,6]
_lock=threading.Lock()
_initialized=None
CATALOG=[{'id':COLLECTION,'name':'Sentinel-2 地表反射率（Harmonized）','aliases':['sentinel','sentinel-2','哨兵','植被','ndvi','vegetation','地表反射率'],'bands':{'red':'B4','nir':'B8','quality':'SCL'},'reflectance_scale':0.0001,'resolution_m':10,'quality_resolution_m':20,'supported_tools':['earthengine.ndvi'],'documentation':'https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED'}]

def configuration():
    extra=os.environ.get('GEOSPACE_GEE_SITE')
    if extra and Path(extra).is_dir() and extra not in sys.path:sys.path.append(extra)
    return {'project_configured':bool(os.environ.get('GEOSPACE_GEE_PROJECT')),'sdk_available':importlib.util.find_spec('ee') is not None,'read_only':True,'max_pixels':MAX_PIXELS,'execution_verified':False}

def sdk():
    global _initialized
    status=configuration()
    if not status['project_configured']:raise ToolError('请在GIS服务端配置 GEOSPACE_GEE_PROJECT，并完成本机Earth Engine授权。',503)
    if not status['sdk_available']:raise ToolError('Earth Engine可选SDK未安装；请配置GEOSPACE_GEE_SITE，核心GIS仍可使用。',503)
    import ee
    project=os.environ['GEOSPACE_GEE_PROJECT']
    with _lock:
        if _initialized!=project:
            cloud_call(lambda:ee.Initialize(project=project))
            ee.data.setDeadline(90000)
            _initialized=project
    return ee

def cloud_call(callback):
    try:return callback()
    except ToolError:raise
    except Exception as error:
        message=str(error).lower()
        if any(s in message for s in ['credential','authenticate','invalid_grant','unauthenticated']):hint='本机授权失效或缺失，请重新登录Earth Engine。'
        elif any(s in message for s in ['permission','registered','access denied','403']):hint='项目权限、登记或API访问受限，请检查当前配置项目。'
        elif any(s in message for s in ['quota','429','too many','resource_exhausted']):hint='Earth Engine配额或请求限制，请稍后按原任务条件重试。'
        else:hint='Earth Engine请求未完成，请检查网络、项目状态和查询范围。'
        raise ToolError(hint+' ('+type(error).__name__+')',503) from None

def grid(transform,bbox,crs):
    a,b,x0,d,e,y0=transform
    if b or d or a!=10 or e!=-10:raise ToolError('Expected original north-up 10m B4/B8 source grid')
    west,south,east,north=transform_bounds('EPSG:4326',crs,*bbox,densify_pts=21)
    left=math.floor((west-x0)/a);right=math.ceil((east-x0)/a)
    top=math.floor((north-y0)/e);bottom=math.ceil((south-y0)/e)
    width,height=right-left,bottom-top
    if width<1 or height<1 or width*height>MAX_PIXELS:raise ToolError('GEE成果超过262144像元预算，请缩小AOI；不会自动降低分辨率。',413)
    return [a,0,x0+left*a,0,e,y0+top*e],width,height

def search(query):
    ee=sdk();region=ee.Geometry.Rectangle(list(query.bbox),geodesic=False)
    images=ee.ImageCollection(query.collection_id).filterBounds(region).filterDate(query.start.isoformat(),query.end.isoformat()).sort('CLOUDY_PIXEL_PERCENTAGE')
    selected=cloud_call(lambda:images.limit(query.limit).toList(query.limit).map(lambda item:ee.Image(item).toDictionary(['system:index','system:time_start','CLOUDY_PIXEL_PERCENTAGE','MGRS_TILE'])).getInfo())
    result=[]
    for meta in selected:
        scene=COLLECTION+'/'+meta['system:index'];image=ee.Image(scene)
        red=cloud_call(lambda:image.select('B4').projection().getInfo());nir=cloud_call(lambda:image.select('B8').projection().getInfo())
        if red!=nir:raise ToolError('Scene B4/B8 grids differ; no implicit resampling')
        result.append({'scene_id':scene,'collection_id':COLLECTION,'acquired_at_ms':meta['system:time_start'],'scene_cloud_percent':meta['CLOUDY_PIXEL_PERCENTAGE'],'tile':meta['MGRS_TILE'],'projection':red,'query':query.model_dump(mode='json'),'bands':CATALOG[0]['bands'],'reflectance_scale':0.0001,'quality_classes':CLASSES,'pixel_status':'remote; not a local raster'})
    return result

def compute(record):
    projection=record['projection'];transform,width,height=grid(projection['transform'],record['query']['bbox'],projection['crs'])
    ee=sdk();image=ee.Image(record['scene_id'])
    current=cloud_call(lambda:image.select('B4').projection().getInfo())
    if current!=projection or cloud_call(lambda:image.select('B8').projection().getInfo())!=projection:raise ToolError('Scene source grid changed; search and review again',409)
    red=image.select('B4').multiply(.0001);nir=image.select('B8').multiply(.0001);quality=image.select('SCL')
    valid=red.mask().And(nir.mask()).And(quality.mask()).And(quality.remap(CLASSES,[1,1,1],0).eq(1)).And(red.gte(0)).And(nir.gte(0)).And(red.add(nir).gt(1e-12))
    ndvi=nir.subtract(red).divide(nir.add(red)).updateMask(valid).rename('NDVI').toFloat()
    url=cloud_call(lambda:ndvi.unmask(NODATA,sameFootprint=False).getDownloadURL({'crs':projection['crs'],'crs_transform':transform,'dimensions':[width,height],'format':'GEO_TIFF'}))
    target=urlsplit(url)
    if target.scheme!='https' or not target.hostname or not target.hostname.endswith('.googleapis.com'):raise ToolError('Unexpected Earth Engine download host')
    def download():
        import requests
        chunks=[];size=0
        with requests.get(url,timeout=(15,90),stream=True,allow_redirects=False) as response:
            if response.status_code!=200:raise RuntimeError('Earth Engine download failed')
            for chunk in response.iter_content(1024*1024):
                size+=len(chunk)
                if size>32*1024*1024:raise ToolError('Earth Engine response exceeds 32MiB',413)
                chunks.append(chunk)
        return b''.join(chunks)
    blob=cloud_call(download)
    with MemoryFile(blob) as mem,mem.open() as ds:
        if ds.count!=1 or (ds.width,ds.height)!=(width,height) or ds.crs.to_string()!=projection['crs'] or list(ds.transform)[:6]!=transform:raise ToolError('Cloud export did not preserve the requested source grid')
        values=ds.read(1);mask=np.isfinite(values)&(values!=NODATA)
        if not mask.any():raise ToolError('选中场景在AOI内没有满足SCL4/5/6的有效像元；未更换日期或捏造NDVI。')
        return values,mask,ds.transform,ds.crs,{'scene_id':record['scene_id'],'collection_id':COLLECTION,'query':record['query'],'source_projection':projection,'source_bands':CATALOG[0]['bands'],'reflectance_scale_applied_once':.0001,'quality_classes':CLASSES,'quality_resampling':'nearest neighbour from native 20m SCL to original 10m B4 grid','coverage':'outward-aligned rectangle covering query bbox','formula':'(NIR-red)/(NIR+red)','cloud_computed':True,'sdk_version':ee.__version__,'valid_count':int(mask.sum()),'excluded_count':int(mask.size-mask.sum()),'minimum':float(values[mask].min()),'maximum':float(values[mask].max()),'mean':float(values[mask].astype('float64').mean())}
