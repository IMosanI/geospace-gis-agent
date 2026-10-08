"""Bounded GeoTIFF processing; no GDAL network or user filesystem paths."""
import hashlib, math, struct, zlib
from datetime import datetime,timezone
from uuid import uuid4
from contextlib import contextmanager
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.warp import transform_bounds, reproject, Resampling
from rasterio.transform import from_bounds
from pyproj import CRS, Geod
from .resource_models import RasterDescriptor, RasterBand

MAX_RASTER_BYTES=32*1024*1024
MAX_PIXELS=1_048_576
MAX_CELLS=4_194_304
MAX_BANDS=16
NODATA=float('nan')

def checked_tiff_blocks(blob):
    """Check every TIFF directory, including masks/overviews, before native decode."""
    endian='<' if blob[:2]==b'II' else '>'
    big=blob[2:4] in (b'+\x00',b'\x00+')
    def unpack(code,offset):
        size=struct.calcsize(code)
        if offset<0 or offset+size>len(blob):raise ValueError('invalid TIFF directory offset')
        return struct.unpack_from(endian+code,blob,offset)[0]
    if big and (unpack('H',4)!=8 or unpack('H',6)!=0):raise ValueError('unsupported BigTIFF header')
    pending=[unpack('Q' if big else 'I',8 if big else 4)];seen=set()
    sizes={1:1,3:2,4:4,16:8,18:8};codes={1:'B',3:'H',4:'I',16:'Q',18:'Q'}
    while pending:
        offset=pending.pop()
        if not offset:continue
        if offset in seen or len(seen)>=64:raise ValueError('too many or cyclic TIFF directories')
        seen.add(offset)
        count=unpack('Q' if big else 'H',offset)
        if count>4096:raise ValueError('too many TIFF directory entries')
        start=offset+(8 if big else 2);entry_size=20 if big else 12;inline=8 if big else 4
        tags={}
        for i in range(count):
            at=start+i*entry_size;tag=unpack('H',at);kind=unpack('H',at+2);length=unpack('Q' if big else 'I',at+4)
            if tag not in (256,257,258,277,278,322,323,330):continue
            if kind not in sizes or not 1<=length<=64 or tag not in (258,330) and length!=1 or tag in tags:raise ValueError('invalid or duplicate TIFF block metadata')
            value_at=at+(12 if big else 8)
            pointer=value_at if length*sizes[kind]<=inline else unpack('Q' if big else 'I',value_at)
            values=[unpack(codes[kind],pointer+j*sizes[kind]) for j in range(length)]
            tags[tag]=values
        width=tags.get(256,[0])[0];height=tags.get(257,[0])[0]
        samples=tags.get(277,[1])[0];bits=max(tags.get(258,[8]))
        if not 1<=samples<=MAX_BANDS or bits not in (1,2,4,8,16,32,64) or not width or not height or width*height>MAX_PIXELS or width*height*samples>MAX_CELLS:raise ValueError('TIFF directory exceeds decoded pixel limits')
        block_width=tags.get(322,[width])[0];block_height=tags.get(323,[min(tags.get(278,[height])[0],height)])[0]
        if not block_width or not block_height or block_width*block_height>MAX_PIXELS or block_width*block_height*samples*((bits+7)//8)>16*1024*1024:
            raise ValueError('TIFF decoded block exceeds memory limit')
        pending.extend(tags.get(330,[]))
        pending.append(unpack('Q' if big else 'I',start+count*entry_size))

@contextmanager
def opened(blob):
    if len(blob)>MAX_RASTER_BYTES or blob[:4] not in (b'II*\x00',b'MM\x00*',b'II+\x00',b'MM\x00+'):
        raise ValueError('only bounded GeoTIFF bytes are accepted')
    checked_tiff_blocks(blob)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',GDAL_VRT_ENABLE_PYTHON='NO'):
        with MemoryFile(blob) as mem:
            with mem.open(driver='GTiff') as ds:
                if ds.driver!='GTiff' or ds.crs is None: raise ValueError('a georeferenced GeoTIFF with CRS is required')
                if not 1<=ds.count<=MAX_BANDS or ds.width*ds.height>MAX_PIXELS or ds.width*ds.height*ds.count>MAX_CELLS:
                    raise ValueError('raster exceeds decoded pixel/band limits')
                if any(np.dtype(t).kind not in 'uif' for t in ds.dtypes): raise ValueError('only real numeric raster bands are supported')
                if not all(math.isfinite(x) for x in tuple(ds.transform)[:6]) or ds.transform.a*ds.transform.e-ds.transform.b*ds.transform.d==0:
                    raise ValueError('invalid geotransform')
                yield ds

def band_values(ds,index,scale=None,offset=None):
    if not 1<=index<=ds.count: raise ValueError('band index exceeds source band count')
    raw=ds.read(index,masked=True).astype('float64')
    valid=~np.ma.getmaskarray(raw) & np.isfinite(raw.data)
    scale=ds.scales[index-1] if scale is None else scale
    offset=ds.offsets[index-1] if offset is None else offset
    if not math.isfinite(scale) or not math.isfinite(offset): raise ValueError('nonfinite band calibration')
    values=raw.data*scale+offset
    valid &= np.isfinite(values)
    return values,valid

def stats(values,valid):
    selected=values[valid]
    return {'valid_count':int(selected.size),'minimum':float(selected.min()) if selected.size else None,
            'maximum':float(selected.max()) if selected.size else None,'mean':float(selected.mean()) if selected.size else None}

def describe(blob,name,role='generic',provenance=None):
    if not name.strip() or len(name)>200: raise ValueError('raster name must have 1..200 characters')
    with opened(blob) as ds:
        bounds=transform_bounds(ds.crs,'EPSG:4326',*ds.bounds,densify_pts=21)
        w,s,e,n=bounds
        if not all(math.isfinite(v) for v in bounds) or not -180<=w<e<=180 or not -85<=s<n<=85:
            raise ValueError('raster extent must fit ordinary WGS84 map bounds, without antimeridian/poles')
        bands=[]
        for index in range(1,ds.count+1):
            values,valid=band_values(ds,index)
            nodata=ds.nodatavals[index-1]
            if nodata is not None and math.isinf(nodata): raise ValueError('infinite nodata is unsupported')
            bands.append(RasterBand(index=index,name=(ds.descriptions[index-1] or 'Band '+str(index))[:128],dtype=ds.dtypes[index-1],
                nodata=None if nodata is None or math.isnan(nodata) else nodata,nodata_is_nan=nodata is not None and math.isnan(nodata),
                scale=ds.scales[index-1],offset=ds.offsets[index-1],unit=ds.units[index-1],**stats(values,valid)))
        descriptor=RasterDescriptor(id=str(uuid4()),name=name.strip(),version='sha256:'+hashlib.sha256(blob).hexdigest(),created_at=datetime.now(timezone.utc),
            width=ds.width,height=ds.height,count=ds.count,crs=ds.crs.to_string(),transform=list(tuple(ds.transform)[:6]),bounds=bounds,
            byte_size=len(blob),bands=bands,role=role,provenance=provenance or {})
        from .json_values import validate_web_json_numbers
        validate_web_json_numbers(descriptor.model_dump(mode='json'))
        return descriptor

def encode(values,valid,transform,crs,names=None,unit=None):
    array=np.asarray(values)
    if array.ndim==2: array=array[np.newaxis,:,:]
    if array.shape[1]*array.shape[2]>MAX_PIXELS or array.size>MAX_CELLS: raise ValueError('output raster exceeds pixel limits')
    with np.errstate(over='ignore',invalid='ignore'):
        cast=np.where(valid,array,NODATA).astype('float32')
    if not np.isfinite(cast[:,valid] if np.ndim(valid)==2 else cast[valid]).all(): raise ValueError('output cannot be represented as finite float32')
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',height=array.shape[1],width=array.shape[2],count=array.shape[0],dtype='float32',
                      crs=crs,transform=transform,nodata=NODATA,compress='deflate') as ds:
            ds.write(cast)
            if unit is not None:ds.units=tuple(unit for _ in range(array.shape[0]))
            if names:
                for i,name in enumerate(names,1): ds.set_band_description(i,name)
        blob=mem.read()
    if len(blob)>MAX_RASTER_BYTES: raise ValueError('output GeoTIFF exceeds byte limit')
    return blob

def area(valid,transform,crs):
    crs=CRS.from_user_input(crs)
    if crs.is_projected:
        factor=crs.axis_info[0].unit_conversion_factor*crs.axis_info[1].unit_conversion_factor
        return float(valid.sum()*abs(transform.a*transform.e-transform.b*transform.d)*factor),'projected grid area'
    if crs.to_epsg()==4326 and transform.b==0 and transform.d==0:
        geod=Geod(ellps='WGS84');total=0.0
        for row,count in enumerate(valid.sum(axis=1)):
            x0,y0=transform @ (0,row);x1,y1=transform @ (1,row+1)
            pixel=abs(geod.polygon_area_perimeter([x0,x1,x1,x0],[y0,y0,y1,y1])[0])
            total+=pixel*int(count)
        return float(total),'WGS84 ellipsoidal pixel area'
    return None,'area unavailable for this grid'

def png(rgba):
    h,w,_=rgba.shape
    def chunk(name,data):return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data)&0xffffffff)
    raw=b''.join(b'\x00'+row.tobytes() for row in rgba)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')

def preview(blob,descriptor,band=1):
    with opened(blob) as ds:
        values,valid=band_values(ds,band)
        bounds=transform_bounds('EPSG:4326','EPSG:3857',*descriptor.bounds)
        ratio=(bounds[2]-bounds[0])/(bounds[3]-bounds[1])
        width=max(1,round(512*min(1,ratio)));height=max(1,round(512*min(1,1/ratio)))
        transform=from_bounds(*bounds,width,height)
        warped=np.full((height,width),NODATA,dtype='float64')
        reproject(np.where(valid,values,NODATA),warped,src_transform=ds.transform,src_crs=ds.crs,src_nodata=NODATA,
                  dst_transform=transform,dst_crs='EPSG:3857',dst_nodata=NODATA,resampling=Resampling.nearest)
        ok=np.isfinite(warped)
        minimum,maximum=(-1,1) if descriptor.role in ('ndvi','ndwi','ndbi') else (0,1) if descriptor.role=='mask' else (descriptor.bands[band-1].minimum or 0,descriptor.bands[band-1].maximum or 1)
        scaled=np.where(ok,np.clip((warped-minimum)/(maximum-minimum if maximum!=minimum else 1),0,1),0)
        rgba=np.zeros((height,width,4),dtype='uint8')
        rgba[:,:,0]=(210*(1-scaled)+30*scaled).astype('uint8')
        rgba[:,:,1]=(70*(1-scaled)+205*scaled).astype('uint8')
        rgba[:,:,2]=(45*(1-scaled)+125*scaled).astype('uint8')
        if descriptor.role=='hillshade':
            grey=np.where(ok,np.clip(warped,1,255),0).astype('uint8')
            rgba[:,:,:3]=grey[:,:,None]
        elif descriptor.role=='aspect':
            hue=np.where(ok,warped % 360,0)/60
            chroma=.68; secondary=chroma*(1-np.abs(hue % 2-1)); base=.2
            sectors=np.floor(hue).astype('int32') % 6
            for channel,choices in enumerate([(chroma,secondary,0,0,secondary,chroma),(secondary,chroma,chroma,secondary,0,0),(0,0,secondary,chroma,chroma,secondary)]):
                rgba[:,:,channel]=((np.choose(sectors,choices)+base)*255).astype('uint8')
            rgba[ok&(warped<0),:3]=110
        elif descriptor.role=='ndwi':
            rgba[:,:,0]=(150*(1-scaled)+35*scaled).astype('uint8')
            rgba[:,:,1]=(130*(1-scaled)+145*scaled).astype('uint8')
            rgba[:,:,2]=(90*(1-scaled)+210*scaled).astype('uint8')
        rgba[:,:,3]=ok.astype('uint8')*210
        return png(rgba)
