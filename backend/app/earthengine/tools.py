from datetime import datetime,timezone
from uuid import uuid4
from rasterio.transform import Affine
from rasterio.warp import transform_bounds
from ..registry import Registration,StagedResult,SourceState
from ..schemas import GeoToolSpec,GeoModuleSpec
from ..modules import ModuleDefinition
from ..raster_core import describe,encode
from ..resource_models import RasterDescriptor,RasterBand
from .models import Ndvi, Composite
from . import engine,storage

def handler(data,store):
    record=storage.get(store,data.scene)
    values,valid,transform,crs,metadata=engine.compute(record)
    blob=encode(values,valid,transform,crs,['Earth Engine NDVI'])
    source=data.scene.model_dump(mode='json')
    descriptor=describe(blob,'NDVI / '+record['scene_id'],'ndvi',{'parents':[source],'earthengine':metadata})
    return StagedResult({'type':'RasterResult','raster':descriptor.model_dump(mode='json'),'metadata':metadata},[source],(descriptor,blob))

def preflight(data,sources):
    record=sources['scene'].descriptor
    projection=record['projection'];transform,width,height=engine.grid(projection['transform'],record['query']['bbox'],projection['crs'])
    affine=Affine(*transform);x0,y0=affine@(0,0);x1,y1=affine@(width,height)
    bounds=transform_bounds(projection['crs'],'EPSG:4326',x0,y1,x1,y0,densify_pts=21)
    band=RasterBand(index=1,name='Expected NDVI',dtype='float32',nodata=None,nodata_is_nan=True,scale=1,offset=0,valid_count=-1,minimum=None,maximum=None,mean=None)
    return SourceState(RasterDescriptor(id=str(uuid4()),name='Expected Earth Engine NDVI',version='compile-only',created_at=datetime.now(timezone.utc),width=width,height=height,count=1,crs=projection['crs'],transform=transform,bounds=bounds,byte_size=0,bands=[band],role='ndvi'),fields_known=False)

def composite_handler(data,store):
    values,valid,transform,crs,band_names,metadata=engine.compute_composite(data)
    blob=encode(values,valid,transform,crs,band_names)
    title=f'S2合成 {data.start.isoformat()}~{data.end.isoformat()} ({int(round(data.scale_m))}m)'
    descriptor=describe(blob,title[:200],'generic',{'parents':[],'earthengine':metadata})
    return StagedResult({'type':'RasterResult','raster':descriptor.model_dump(mode='json'),'metadata':metadata},[],(descriptor,blob))

def composite_preflight(data,sources):
    bands=engine.BAND_PRESETS[data.band_preset]
    transform,width,height,crs_str=engine.composite_grid(data.bbox,data.target_crs,data.scale_m,len(bands))
    affine=Affine(*transform);x0,y0=affine@(0,0);x1,y1=affine@(width,height)
    bounds=transform_bounds(crs_str,'EPSG:4326',x0,y1,x1,y0,densify_pts=21)
    band_descriptors=[RasterBand(index=i+1,name=engine.BAND_LABELS[b],dtype='float32',nodata=None,nodata_is_nan=True,scale=1,offset=0,valid_count=-1,minimum=None,maximum=None,mean=None) for i,b in enumerate(bands)]
    return SourceState(RasterDescriptor(id=str(uuid4()),name='Expected Sentinel-2 Composite',version='compile-only',created_at=datetime.now(timezone.utc),width=width,height=height,count=len(bands),crs=crs_str,transform=transform,bounds=bounds,byte_size=0,bands=band_descriptors,role='generic'),fields_known=False)

def module_definition():
    spec=GeoToolSpec(id='earthengine.ndvi',name='Earth Engine Sentinel-2 NDVI',description='Compute NDVI in Earth Engine for a versioned project scene returned by GEE search. B4/B8 surface reflectance scaled once by 0.0001; SCL classes 4/5/6, native20m SCL nearest-neighbour on original10m B4 grid. Query bbox is outward-aligned, max262144 pixels; no automatic coarsening. Publishes a real GeoTIFF raster, not a preview.',version='1.0.0',input_schema=Ndvi.model_json_schema(),output_kind='RasterResult',output_media_type='application/json')
    item=Registration(spec,Ndvi,handler,('scene',),preflight,reference_types={'scene':'resource'},provider='earthengine')
    comp_spec=GeoToolSpec(id='earthengine.s2_composite',name='Earth Engine Sentinel-2 cloud-free composite',description='Compute a cloud-masked Sentinel-2 surface reflectance composite in Earth Engine over a WGS84 bbox and explicit projected grid (EPSG + scale_m). Reflectance scaled once by 0.0001 using SCL quality classes; bounded up to 1,048,576 pixels and 4,194,304 cells.',version='1.0.0',input_schema=Composite.model_json_schema(),output_kind='RasterResult',output_media_type='application/json')
    comp_item=Registration(comp_spec,Composite,composite_handler,(),composite_preflight,reference_types={},provider='earthengine')
    return ModuleDefinition(GeoModuleSpec(id='earthengine.cloud',name='Earth Engine云端遥感',description=spec.description,version='1.0.0',tool_ids=[spec.id,comp_spec.id]),(item,comp_item))
