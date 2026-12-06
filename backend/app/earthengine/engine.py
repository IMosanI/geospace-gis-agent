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
from ..raster_core import MAX_CELLS, MAX_PIXELS as CORE_MAX_PIXELS
from ..registry import ToolError
from .models import COLLECTION

MAX_PIXELS=262144
NODATA=-9999.0
CLASSES=[4,5,6]
BAND_PRESETS={
    'all_6band':('B2','B3','B4','B8','B11','B12'),
    'water_4band':('B3','B4','B8','B11'),
    'rgb_nir':('B2','B3','B4','B8'),
}
BAND_LABELS={
    'B2':'Blue (B2)',
    'B3':'Green (B3)',
    'B4':'Red (B4)',
    'B8':'NIR (B8)',
    'B11':'SWIR1 (B11)',
    'B12':'SWIR2 (B12)',
}
_lock=threading.Lock()
_initialized=None
CATALOG=[{'id':COLLECTION,'name':'Sentinel-2 地表反射率（Harmonized）','aliases':['sentinel','sentinel-2','哨兵','植被','ndvi','ndwi','mndwi','水体','合成','vegetation','water','地表反射率'],'bands':{'blue':'B2','green':'B3','red':'B4','nir':'B8','swir1':'B11','swir2':'B12','quality':'SCL'},'reflectance_scale':0.0001,'resolution_m':10,'quality_resolution_m':20,'supported_tools':['earthengine.ndvi','earthengine.s2_composite'],'documentation':'https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED'}]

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
            ee.data.setDeadline(180000)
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


def composite_grid(bbox,target_crs,scale_m,band_count):
    from pyproj import CRS
    crs=CRS.from_user_input(target_crs)
    if not crs.is_projected or len(crs.axis_info)!=2 or any(abs(ax.unit_conversion_factor-1.0)>1e-6 for ax in crs.axis_info[:2]):
        raise ToolError('区域合成需要以米为单位的二维投影坐标系')
    west,south,east,north=transform_bounds('EPSG:4326',crs,*bbox,densify_pts=21)
    step=float(scale_m)
    left=math.floor(west/step)*step;right=math.ceil(east/step)*step
    bottom=math.floor(south/step)*step;top=math.ceil(north/step)*step
    width=max(1,round((right-left)/step));height=max(1,round((top-bottom)/step))
    if width*height>CORE_MAX_PIXELS or width*height*band_count>MAX_CELLS:
        raise ToolError('GEE区域合成超过像元预算（单波段最多 1,048,576 像元，总单元最多 4,194,304），请增大分辨率或缩小范围。',413)
    return [step,0.0,float(left),0.0,-step,float(top)],width,height,crs.to_string()


def compute_composite(data):
    bands=BAND_PRESETS[data.band_preset]
    transform,width,height,crs_str=composite_grid(data.bbox,data.target_crs,data.scale_m,len(bands))
    ee=sdk()
    region=ee.Geometry.Rectangle(list(data.bbox),geodesic=False)
    filtered=(ee.ImageCollection(data.collection_id)
              .filterBounds(region)
              .filterDate(data.start.isoformat(),data.end.isoformat())
              .filter(ee.Filter.lte('CLOUDY_PIXEL_PERCENTAGE',float(data.max_cloud_percent))))
    image_count=cloud_call(lambda:int(filtered.size().getInfo()))
    if image_count<=0:
        raise ToolError('指定范围、日期与云量上限内没有可用 Sentinel-2 影像；未自动更改条件。',404)
    sample_scene_ids=cloud_call(lambda:filtered.sort('CLOUDY_PIXEL_PERCENTAGE').limit(20).aggregate_array('system:index').getInfo())
    quality_classes=list(data.quality_values)
    def prepare(image):
        scl=image.select('SCL')
        clear=scl.remap(quality_classes,[1]*len(quality_classes),0).eq(1)
        spectral=image.select(list(bands)).multiply(0.0001)
        nonneg=spectral.reduce(ee.Reducer.min()).gte(0)
        return spectral.updateMask(scl.mask().And(clear).And(nonneg))
    prepared=filtered.map(prepare)
    if data.reducer=='median':
        composite=prepared.median()
    elif data.reducer=='mean':
        composite=prepared.mean()
    else:
        composite=prepared.reduce(ee.Reducer.percentile([25])).rename(list(bands))
    export_img=composite.select(list(bands)).toFloat().unmask(NODATA,sameFootprint=False)
    url=cloud_call(lambda:export_img.getDownloadURL({'crs':crs_str,'crs_transform':transform,'dimensions':[width,height],'format':'GEO_TIFF'}))
    target=urlsplit(url)
    if target.scheme!='https' or not target.hostname or not target.hostname.endswith('.googleapis.com'):
        raise ToolError('Unexpected Earth Engine download host')
    def download():
        import time
        import requests
        for attempt in range(2):
            chunks=[];size=0
            try:
                with requests.get(url,timeout=(15,180),stream=True,allow_redirects=False) as response:
                    if response.status_code in (429,500,502,503,504) and attempt==0:
                        time.sleep(2)
                        continue
                    if response.status_code!=200:
                        raise ToolError(f'Earth Engine影像导出请求失败（HTTP {response.status_code}），请稍后重试。',503)
                    for chunk in response.iter_content(1024*1024):
                        size+=len(chunk)
                        if size>32*1024*1024:raise ToolError('Earth Engine response exceeds 32MiB',413)
                        chunks.append(chunk)
                return b''.join(chunks)
            except (requests.exceptions.Timeout,requests.exceptions.ConnectionError):
                if attempt==0:
                    time.sleep(2)
                    continue
                raise
    blob=cloud_call(download)
    from pyproj import CRS
    with MemoryFile(blob) as mem,mem.open() as ds:
        if ds.count!=len(bands) or (ds.width,ds.height)!=(width,height) or CRS.from_user_input(ds.crs)!=CRS.from_user_input(crs_str) or not np.allclose(list(ds.transform)[:6],transform,rtol=0,atol=1e-6):
            raise ToolError('Cloud composite export did not preserve the requested grid')
        values=ds.read().astype('float64')
        mask=np.isfinite(values)&(values!=NODATA)
        if not np.all(mask,axis=0).any():
            raise ToolError('指定时相合成后在研究区内没有全部波段都有效的像元；请调整时间范围或云量上限。')
        common=np.all(mask,axis=0)
        band_names=[BAND_LABELS[b] for b in bands]
        metadata={
            'collection_id':data.collection_id,'bbox':list(data.bbox),'start':data.start.isoformat(),'end':data.end.isoformat(),
            'band_preset':data.band_preset,'bands':list(bands),'band_names':band_names,'target_crs':crs_str,'scale_m':float(data.scale_m),
            'max_cloud_percent':float(data.max_cloud_percent),'reducer':data.reducer,'quality_values':quality_classes,
            'image_count':image_count,'sample_scene_ids':list(sample_scene_ids or []),
            'reflectance_scale_applied_once':0.0001,'coverage':'outward-aligned projected rectangle covering query bbox',
            'valid_pixel_count':int(common.sum()),'total_pixel_count':int(common.size),
            'valid_fraction':float(common.sum()/common.size) if common.size else 0.0,
            'cloud_computed':True,'sdk_version':ee.__version__,
        }
        return values,mask,ds.transform,ds.crs,band_names,metadata
