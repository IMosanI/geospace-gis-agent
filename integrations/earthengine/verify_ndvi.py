"""Reproducible, bounded Earth Engine -> real GeoTIFF acceptance workflow.

Uses existing local OAuth credentials; never logs tokens or download URLs.
This is an optional integration probe, not yet a registered Agent provider.
"""
import argparse
from datetime import date,datetime,timezone
import hashlib
import json
import math
from pathlib import Path
import sys
import urllib.parse

COLLECTION='COPERNICUS/S2_SR_HARMONIZED'
CATALOG='https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED'
MAX_PIXELS=262144
NODATA=-9999.0
CLEAR_CLASSES=[4,5,6]  # vegetation, bare/not vegetated, water; excludes unclassified


def grid_for_bounds(transform,bounds):
    a,b,x0,d,e,y0=transform
    if b or d or a<=0 or e>=0:raise ValueError('Expected north-up source grid')
    west,south,east,north=bounds
    left=math.floor((west-x0)/a);right=math.ceil((east-x0)/a)
    top=math.floor((north-y0)/e);bottom=math.ceil((south-y0)/e)
    width,height=right-left,bottom-top
    if width<1 or height<1 or width*height>MAX_PIXELS:
        raise ValueError('Choose a smaller AOI: output grid exceeds 262144 pixels')
    return [a,0,x0+left*a,0,e,y0+top*e],width,height


def validate_query(bbox,start,end):
    if len(bbox)!=4 or not all(math.isfinite(v) for v in bbox):raise ValueError('Finite WGS84 bbox required')
    w,s,e,n=bbox
    if not -180<=w<e<=180 or not -80<=s<n<=84:raise ValueError('Invalid WGS84 study area')
    first,last=date.fromisoformat(start),date.fromisoformat(end)
    if not 0<(last-first).days<=366:raise ValueError('Provide an ordered date interval of at most 366 days')


def write_tiff(path,values,profile,names):
    import rasterio
    profile.update(driver='GTiff',count=len(values),dtype='float32',nodata=NODATA,compress='deflate')
    with rasterio.open(path,'w',**profile) as dst:
        dst.write(values.astype('float32'))
        dst.descriptions=tuple(names)
        dst.scales=tuple(1.0 for _ in names);dst.offsets=tuple(0.0 for _ in names)
        dst.update_tags(source='Google Earth Engine / '+COLLECTION,calibration='Reflectance already scaled by 0.0001 exactly once; output scale=1',quality_classes=json.dumps(CLEAR_CLASSES))


def run(args):
    import ee
    import numpy as np
    import requests
    import rasterio
    from rasterio.io import MemoryFile
    validate_query(args.bbox,args.start,args.end)
    output=Path(args.output).resolve()
    if output.exists() and any(output.iterdir()):raise ValueError('Use a new empty output directory')
    output.mkdir(parents=True,exist_ok=True)
    ee.Initialize(project=args.project);ee.data.setDeadline(90000)
    region=ee.Geometry.Rectangle(args.bbox,geodesic=False)
    collection=ee.ImageCollection(COLLECTION).filterBounds(region).filterDate(args.start,args.end).sort('CLOUDY_PIXEL_PERCENTAGE')
    candidates=collection.limit(10).toList(10).map(lambda item:ee.Image(item).toDictionary(['system:index','system:time_start','CLOUDY_PIXEL_PERCENTAGE','MGRS_TILE'])).getInfo()
    if not candidates:raise ValueError('No scenes in the requested place and date interval')
    chosen=candidates[0];scene_id=COLLECTION+'/'+chosen['system:index']
    image=ee.Image(scene_id)
    projection=image.select('B4').projection().getInfo()
    if projection!=image.select('B8').projection().getInfo():raise ValueError('Red and NIR grids differ')
    if projection['transform'][0]!=10 or projection['transform'][4]!=-10:raise ValueError('Unexpected source resolution')
    coordinates=region.transform(projection['crs'],1).bounds(1,projection['crs']).coordinates().getInfo()[0]
    bounds=[min(p[0] for p in coordinates),min(p[1] for p in coordinates),max(p[0] for p in coordinates),max(p[1] for p in coordinates)]
    transform,width,height=grid_for_bounds(projection['transform'],bounds)
    x0,y0=transform[2],transform[5]
    grid_region=ee.Geometry.Rectangle([x0,y0-10*height,x0+10*width,y0],proj=projection['crs'],geodesic=False)
    red=image.select('B4').multiply(.0001).rename('red')
    nir=image.select('B8').multiply(.0001).rename('nir')
    scl=image.select('SCL').rename('SCL')
    clear=scl.remap(CLEAR_CLASSES,[1]*len(CLEAR_CLASSES),0).eq(1)
    valid=red.mask().And(nir.mask()).And(scl.mask()).And(clear).And(red.gte(0)).And(nir.gte(0)).And(red.add(nir).gt(1e-12)).rename('valid')
    ndvi=nir.subtract(red).divide(nir.add(red)).updateMask(valid).rename('NDVI').toFloat()
    reducer=ee.Reducer.minMax().combine(ee.Reducer.mean().unweighted(),sharedInputs=True).combine(ee.Reducer.count(),sharedInputs=True)
    cloud_stats=ndvi.reduceRegion(reducer=reducer,geometry=grid_region,crs=projection['crs'],crsTransform=transform,maxPixels=MAX_PIXELS,bestEffort=False).getInfo()
    bundle=ee.Image.cat([red,nir,scl,valid,ndvi]).toFloat().unmask(NODATA,sameFootprint=False)
    url=bundle.getDownloadURL({'crs':projection['crs'],'crs_transform':transform,'dimensions':[width,height],'format':'GEO_TIFF'})
    target=urllib.parse.urlsplit(url)
    if target.scheme!='https' or not target.hostname or not target.hostname.endswith('.googleapis.com'):raise ValueError('Unexpected SDK download destination')
    parts=[];total=0
    with requests.get(url,timeout=(15,120),stream=True) as response:
        response.raise_for_status()
        for chunk in response.iter_content(1024*1024):
            total+=len(chunk)
            if total>32*1024*1024:raise ValueError('GEE response exceeds download budget')
            parts.append(chunk)
    blob=b''.join(parts)
    with MemoryFile(blob) as mem,mem.open() as ds:
        if ds.count!=5 or ds.width!=width or ds.height!=height:raise ValueError('Unexpected exported grid or bands')
        if ds.crs.to_string()!=projection['crs'] or list(ds.transform)[:6]!=transform:raise ValueError('Export did not preserve requested grid')
        pixels=ds.read();profile=ds.profile.copy()
    red_values,nir_values,quality,cloud_valid,cloud_ndvi=pixels
    expected_valid=(red_values!=NODATA)&(nir_values!=NODATA)&np.isfinite(red_values)&np.isfinite(nir_values)&np.isin(quality,CLEAR_CLASSES)&(red_values>=0)&(nir_values>=0)&(red_values+nir_values>1e-12)
    if not np.array_equal(cloud_valid==1,expected_valid):raise ValueError('Cloud and local quality masks differ')
    if not np.array_equal(cloud_ndvi!=NODATA,expected_valid):raise ValueError('NDVI output mask differs')
    if not expected_valid.any():raise ValueError('Selected scene has no clear valid pixels; do not infer vegetation')
    expected=(nir_values[expected_valid].astype('float64')-red_values[expected_valid])/(nir_values[expected_valid].astype('float64')+red_values[expected_valid])
    actual=cloud_ndvi[expected_valid].astype('float64');error=float(np.max(np.abs(actual-expected)))
    if error>1e-6:raise ValueError('Cloud NDVI differs from local formula')
    local={'valid_count':int(expected_valid.sum()),'minimum':float(actual.min()),'maximum':float(actual.max()),'mean':float(actual.mean())}
    for source,key in [('NDVI_count','valid_count'),('NDVI_min','minimum'),('NDVI_max','maximum'),('NDVI_mean','mean')]:
        if not np.isclose(cloud_stats[source],local[key],rtol=1e-6,atol=1e-6):raise ValueError('Cloud summary differs: '+source)
    write_tiff(output/'gee-inputs.tif',pixels[:3],profile,['Red surface reflectance (B4)','NIR surface reflectance (B8)','Scene classification (SCL; nearest neighbour)'])
    write_tiff(output/'gee-ndvi.tif',pixels[4:5],profile,['NDVI (GEE; SCL classes 4/5/6)'])
    result={'status':'verified','created_at':datetime.now(timezone.utc).isoformat(),'sdk_version':ee.__version__,'collection':COLLECTION,'catalog':CATALOG,'query':{'bbox':args.bbox,'start_inclusive':args.start,'end_exclusive':args.end,'returned_limit':10},'candidates':candidates,'selected_scene':scene_id,'selection':'lowest scene-level cloud percentage among returned matches; AOI validity checked separately','source_bands':{'red':'B4','nir':'B8','quality':'SCL'},'reflectance_scale_applied_once':.0001,'quality_classes':CLEAR_CLASSES,'quality_resampling':'nearest neighbour from native 20m SCL to original B4 10m grid','output_grid':{'crs':projection['crs'],'transform':transform,'width':width,'height':height,'coverage':'outward-aligned rectangle covering requested WGS84 bbox'},'mask_equal':True,'maximum_formula_error':error,'cloud_statistics':cloud_stats,'local_statistics':local,'files':{f.name:{'bytes':f.stat().st_size,'sha256':hashlib.sha256(f.read_bytes()).hexdigest()} for f in output.glob('*.tif')}}
    (output/'receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+chr(10))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--project',required=True);parser.add_argument('--bbox',required=True,nargs=4,type=float);parser.add_argument('--start',required=True);parser.add_argument('--end',required=True);parser.add_argument('--output',required=True);args=parser.parse_args()
    try:
        result=run(args);print(json.dumps({'status':result['status'],'selected_scene':result['selected_scene'],'grid':result['output_grid'],'statistics':result['local_statistics'],'max_error':result['maximum_formula_error']},ensure_ascii=False))
    except Exception as error:
        # Vendor errors may contain signed URLs. Keep details out of normal logs.
        print(json.dumps({'status':'failed','error_type':type(error).__name__,'hint':'Check project/authentication, network, AOI, scene masks and output budget.'}));return 1
    return 0

if __name__=='__main__':sys.exit(main())
