"""Bounded GeoTIFF processing; no GDAL network or user filesystem paths."""
import hashlib, math, struct, zlib
from datetime import datetime,timezone
from uuid import uuid4
from contextlib import contextmanager, ExitStack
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

class RasterSizeError(ValueError):
    def __init__(self, width, height, samples):
        self.width, self.height, self.samples = width, height, samples
        super().__init__(f'TIFF directory exceeds decoded pixel limits ({width}x{height}, {samples} bands)')


def checked_tiff_blocks(blob, *, limit_pixels=True, working_layout=None):
    """Bound every TIFF directory and block table before any native GDAL open."""
    endian='<' if blob[:2]==b'II' else '>'
    big=blob[2:4] in (b'+\x00',b'\x00+')
    def unpack(code,offset):
        size=struct.calcsize(code)
        if offset<0 or offset+size>len(blob):raise ValueError('invalid TIFF directory offset')
        return struct.unpack_from(endian+code,blob,offset)[0]
    if big and (unpack('H',4)!=8 or unpack('H',6)!=0):raise ValueError('unsupported BigTIFF header')
    pending=[unpack('Q' if big else 'I',8 if big else 4)];seen=set()
    sizes={1:1,3:2,4:4,16:8,18:8};codes={1:'B',3:'H',4:'I',16:'Q',18:'Q'}
    array_tags={273,279,324,325}
    total_blocks=0
    while pending:
        offset=pending.pop()
        if not offset:continue
        if offset in seen or len(seen)>=64:raise ValueError('too many or cyclic TIFF directories')
        seen.add(offset)
        count=unpack('Q' if big else 'H',offset)
        if count>4096:raise ValueError('too many TIFF directory entries')
        start=offset+(8 if big else 2);entry_size=20 if big else 12;inline=8 if big else 4
        if start+count*entry_size+(8 if big else 4)>len(blob):raise ValueError('invalid TIFF directory extent')
        tags={};arrays={}
        for i in range(count):
            at=start+i*entry_size;tag=unpack('H',at);kind=unpack('H',at+2);length=unpack('Q' if big else 'I',at+4)
            if tag not in (256,257,258,259,277,278,284,317,322,323,330) and tag not in array_tags:continue
            if kind not in sizes or tag in tags or tag in arrays:raise ValueError('invalid or duplicate TIFF block metadata')
            if tag in array_tags:
                if kind not in (3,4,16,18) or not 1<=length<=1_000_000:raise ValueError('TIFF block table exceeds metadata limit')
            elif not 1<=length<=64 or tag not in (258,330) and length!=1:
                raise ValueError('invalid TIFF block metadata')
            value_at=at+(12 if big else 8)
            pointer=value_at if length*sizes[kind]<=inline else unpack('Q' if big else 'I',value_at)
            if pointer<0 or pointer+length*sizes[kind]>len(blob):raise ValueError('TIFF block metadata array exceeds file bounds')
            if tag in array_tags:
                arrays[tag]=(pointer,length,sizes[kind])
            else:
                tags[tag]=[unpack(codes[kind],pointer+j*sizes[kind]) for j in range(length)]
        width=tags.get(256,[0])[0];height=tags.get(257,[0])[0]
        samples=tags.get(277,[1])[0];bits=max(tags.get(258,[8]))
        if not 1<=samples<=MAX_BANDS or bits not in (1,2,4,8,16,32,64) or not width or not height:
            raise ValueError('TIFF directory exceeds decoded pixel limits')
        if limit_pixels and (width*height>MAX_PIXELS or width*height*samples>MAX_CELLS):
            raise RasterSizeError(width, height, samples)
        block_width=tags.get(322,[width])[0];block_height=tags.get(323,[min(tags.get(278,[height])[0],height)])[0]
        pixels = block_width*block_height
        decoded = pixels*samples*((bits+7)//8)
        oversized = pixels>MAX_PIXELS or decoded>16*1024*1024
        if not pixels or oversized and (limit_pixels or working_layout is None or len(seen)!=1):
            raise ValueError('TIFF decoded block exceeds memory limit')
        planar=tags.get(284,[1])[0]
        if planar not in (1,2):raise ValueError('unsupported TIFF planar layout')
        tiled=322 in tags or 323 in tags
        if tiled and not (322 in tags and 323 in tags):raise ValueError('incomplete TIFF tile metadata')
        blocks=((width+block_width-1)//block_width)*((height+block_height-1)//block_height)*(samples if planar==2 else 1)
        total_blocks+=blocks
        if total_blocks>1_000_000:raise ValueError('TIFF block count exceeds metadata limit')
        if max(width,height)>=2**31:raise ValueError('TIFF dimensions exceed GDAL limits')
        offset_tag,count_tag=(324,325) if tiled else (273,279)
        if set(arrays)!={offset_tag,count_tag} or any(arrays[tag][1]!=blocks for tag in (offset_tag,count_tag)):
            raise ValueError('TIFF block offset/count tables must match the bounded image layout')
        if oversized:
            compression=tags.get(259,[1])[0]
            predictor=tags.get(317,[1])[0]
            working_layout.update(bytes=decoded)
            if (not tiled and samples==1 and bits>=8 and compression in (1,8,32946)
                    and predictor in (1,2) and blocks<=4096):
                working_layout.update(strips=[],endian=endian,compressed=compression!=1,
                                      bits=bits,predictor=predictor,height=block_height)
            elif decoded>256*1024*1024:
                raise ValueError('TIFF decoded block exceeds native decoder memory limit')
        # Copy only small table slices. A whole million-entry Python list would
        # make the safety check itself allocate tens of MiB.
        for first in range(0,blocks,16384):
            amount=min(16384,blocks-first)
            values=[]
            for tag in (offset_tag,count_tag):
                pointer,length,itemsize=arrays[tag]
                values.append(np.frombuffer(blob,dtype=endian+'u'+str(itemsize),count=amount,offset=pointer+first*itemsize).copy().astype('uint64'))
            offsets,counts=values
            if np.any(counts>len(blob)) or np.any(offsets>len(blob)) or np.any(offsets>len(blob)-counts) or np.any((offsets==0)!=(counts==0)) or np.any((offsets>0)&(offsets<(16 if big else 8))):
                raise ValueError('TIFF compressed block offset/count exceeds file bounds')
            if oversized and 'strips' in working_layout:
                if np.any(counts==0):
                    del working_layout['strips']
                    if decoded>256*1024*1024:
                        raise ValueError('TIFF sparse block exceeds native decoder memory limit')
                else:
                    working_layout['strips'].extend(zip(offsets.tolist(),counts.tolist()))
        pending.extend(tags.get(330,[]))
        pending.append(unpack('Q' if big else 'I',start+count*entry_size))

class RasterAnalysisBudgetError(ValueError):
    """The source can be stored/viewed, but not loaded for full-array analysis."""

    def __init__(self, width, height, count, byte_size):
        pixels = width * height
        self.raster = {'width': width, 'height': height, 'bands': count, 'pixels': pixels,
                       'cells': pixels * count, 'byte_size': byte_size}
        self.limits = {'pixels': MAX_PIXELS, 'cells': MAX_CELLS, 'byte_size': MAX_RASTER_BYTES}
        self.exceeded = [k for k, limit in self.limits.items() if self.raster[k] > limit]
        super().__init__(
            f'full-resolution raster analysis exceeds the bounded array budget '
            f'({width} × {height}, {count} bands, {byte_size:,} bytes); '
            'crop or split the original raster before analysis')


def check_full_resolution_budget(width, height, count, byte_size):
    """Keep metadata-only tool preflight and full array reads on the same budget."""
    pixels = width * height
    if pixels > MAX_PIXELS or pixels * count > MAX_CELLS or byte_size > MAX_RASTER_BYTES:
        raise RasterAnalysisBudgetError(width, height, count, byte_size)


@contextmanager
def opened(blob, *, allow_large=False):
    from .large_rasters import ManagedRasterFile, checked_managed_tiff
    managed = isinstance(blob, ManagedRasterFile)
    if managed:
        read_path=checked_managed_tiff(blob.path)
    else:
        if len(blob)>MAX_RASTER_BYTES or blob[:4] not in (b'II*\x00',b'MM\x00*',b'II+\x00',b'MM\x00+'):
            raise ValueError('only bounded GeoTIFF bytes are accepted')
        checked_tiff_blocks(blob)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',GDAL_VRT_ENABLE_PYTHON='NO',GDAL_CACHEMAX=16*1024*1024):
        with ExitStack() as stack:
            if managed:
                ds = stack.enter_context(rasterio.open(read_path, driver='GTiff'))
            else:
                mem = stack.enter_context(MemoryFile(blob))
                ds = stack.enter_context(mem.open(driver='GTiff'))
            effective_crs = blob.effective_crs if managed else ds.crs
            if ds.driver!='GTiff' or effective_crs is None: raise ValueError('a georeferenced GeoTIFF with CRS is required')
            if not allow_large:
                check_full_resolution_budget(ds.width, ds.height, ds.count, blob.byte_size if managed else len(blob))
            if not 1<=ds.count<=MAX_BANDS or any(np.dtype(t).kind not in 'uif' for t in ds.dtypes): raise ValueError('only supported real numeric raster bands are accepted')
            if not all(math.isfinite(x) for x in tuple(ds.transform)[:6]) or ds.transform.a*ds.transform.e-ds.transform.b*ds.transform.d==0:
                raise ValueError('invalid geotransform')
            if managed and (ds.crs is None or CRS.from_user_input(ds.crs) != CRS.from_user_input(blob.effective_crs)):
                class EffectiveDataset:
                    crs = CRS.from_user_input(blob.effective_crs)
                    def __getattr__(self, name): return getattr(ds, name)
                yield EffectiveDataset()
            else:
                yield ds

def band_values(ds,index,scale=None,offset=None,*,window=None):
    if not 1<=index<=ds.count: raise ValueError('band index exceeds source band count')
    source=ds.read(index,masked=True,**({'window':window} if window is not None else {}))
    if source.dtype.kind in 'ui' and source.dtype.itemsize==8:
        selected=source.compressed()
        if np.any(selected>2**53-1) or (source.dtype.kind=='i' and np.any(selected<-(2**53-1))):
            raise ValueError('64-bit integer pixels exceed exact float64 analysis range')
    raw=source.astype('float64')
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

def clean_band_name(name, limit=128):
    text = str(name or '').strip()
    if len(text) <= limit:
        return text
    cut = text[:limit - 1].rstrip(' (（/·-—_,，')
    return (cut or text[:limit - 1]) + '…'

def describe(blob,name,role='generic',provenance=None):
    from .large_rasters import ManagedRasterFile, describe_path
    from .windowed_rasters import OutputFile, band_stats
    derived = isinstance(blob, OutputFile)
    if isinstance(blob, ManagedRasterFile):
        from types import SimpleNamespace
        digest=hashlib.sha256()
        with blob.path.open('rb') as stream:
            while chunk:=stream.read(4*1024*1024): digest.update(chunk)
        if not derived:
            descriptor=describe_path(blob.path, blob.path.name, SimpleNamespace(name=name,source_crs=blob.effective_crs,override_source_crs=True),digest.hexdigest())
            return descriptor.model_copy(update={'role':role,'provenance':{**descriptor.provenance,**(provenance or {})}})
    if not name.strip() or len(name)>200: raise ValueError('raster name must have 1..200 characters')
    with opened(blob, allow_large=derived) as ds:
        bounds=transform_bounds(ds.crs,'EPSG:4326',*ds.bounds,densify_pts=21)
        w,s,e,n=bounds
        if not all(math.isfinite(v) for v in bounds) or not -180<=w<e<=180 or not -85<=s<n<=85:
            raise ValueError('raster extent must fit ordinary WGS84 map bounds, without antimeridian/poles')
        bands=[]
        for index in range(1,ds.count+1):
            summary=band_stats(ds,index) if derived else stats(*band_values(ds,index))
            nodata=ds.nodatavals[index-1]
            if nodata is not None and math.isinf(nodata): raise ValueError('infinite nodata is unsupported')
            bands.append(RasterBand(index=index,name=clean_band_name(ds.descriptions[index-1] or 'Band '+str(index),128),dtype=ds.dtypes[index-1],
                nodata=None if nodata is None or math.isnan(nodata) else nodata,nodata_is_nan=nodata is not None and math.isnan(nodata),
                scale=ds.scales[index-1],offset=ds.offsets[index-1],unit=ds.units[index-1],**summary))
        provenance = dict(provenance or {})
        if derived:
            provenance.update(storage='managed_derived_tiff', band_statistics='full resolution, calibrated values',
                              full_resolution_analysis_supported=True,
                              full_array_conversion_supported=(ds.width*ds.height<=MAX_PIXELS and
                                ds.width*ds.height*ds.count<=MAX_CELLS and blob.byte_size<=MAX_RASTER_BYTES))
        if 'spectral' not in provenance:
            from .band_roles import spectral_info
            spectral = spectral_info(ds, name)
            if spectral.get('continuous_semantics') or spectral['mask_indices'] or (ds.count >= 2 and (spectral['roles'] or spectral['sensor'])):
                provenance['spectral'] = spectral
        version=digest.hexdigest() if derived else hashlib.sha256(blob).hexdigest()
        descriptor=RasterDescriptor(id=str(uuid4()),name=name.strip(),version='sha256:'+version,created_at=datetime.now(timezone.utc),
            width=ds.width,height=ds.height,count=ds.count,crs=ds.crs.to_string(),transform=list(tuple(ds.transform)[:6]),bounds=bounds,
            byte_size=blob.byte_size if derived else len(blob),bands=bands,role=role,provenance=provenance or {})
        from .json_values import validate_web_json_numbers
        validate_web_json_numbers(descriptor.model_dump(mode='json'))
        return descriptor

def encode(values,valid,transform,crs,names=None,unit=None,*,band_units=None,tags=None):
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
            if tags: ds.update_tags(**tags)
            if band_units is not None:ds.units=band_units
            elif unit is not None:ds.units=tuple(unit for _ in range(array.shape[0]))
            if names:
                for i,name in enumerate(names,1): ds.set_band_description(i,clean_band_name(name,128))
        blob=mem.read()
    if len(blob)>MAX_RASTER_BYTES: raise ValueError('output GeoTIFF exceeds byte limit')
    return blob

def analysis_tags(metadata):
    """Expose the area basis and any transition lookup inside the exported file too."""
    import json
    tags = {}
    method = metadata.get('area_method')
    if method:
        title = {'projected grid area': '投影网格面积（未校正投影变形）',
                 'WGS84 ellipsoidal pixel area': 'WGS84 椭球面积'}.get(method, '当前网格无法计算面积')
        metadata['area_label'] = title
        if metadata.get('report'):
            metadata['report'].setdefault('metadata', {}).update(area_method=method, area_label=title)
        tags['GEOSPACE_AREA_METHOD'] = method
    if 'codebook' in metadata:
        tags['GEOSPACE_CODEBOOK'] = json.dumps(metadata['codebook'], separators=(',', ':'))
        tags['GEOSPACE_ENCODING'] = metadata['encoding']
    return tags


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

SOURCE_PREVIEW_ROLES = {'generic', 'enhanced'}
QUALITATIVE_RGB = (
    (37, 99, 235), (16, 185, 129), (245, 158, 11), (239, 68, 68),
    (139, 92, 246), (6, 182, 212), (236, 72, 153), (132, 204, 22),
    (249, 115, 22), (20, 184, 166), (99, 102, 241), (234, 179, 8),
    (217, 70, 239), (14, 165, 233), (34, 197, 94), (251, 113, 133),
)
CHANGE_MATRIX_BINARY_RGBA = {
    0: (0, 0, 0, 0),
    1: (229, 77, 66, 230),
    2: (16, 185, 129, 235),
    3: (29, 111, 214, 230),
}


def preview(blob,descriptor,band=None):
    if band is None and descriptor.role in SOURCE_PREVIEW_ROLES:
        from .raster_display import render_preview
        return render_preview(blob, descriptor)
    band = 1 if band is None else band
    with opened(blob, allow_large=True) as ds:
        if not 1 <= band <= ds.count: raise ValueError('band index exceeds source band count')
        sample_width=min(512,ds.width);sample_height=min(512,ds.height)
        raw=ds.read(band,out_shape=(sample_height,sample_width),masked=True,resampling=Resampling.nearest).astype('float64')
        values=raw.data*ds.scales[band-1]+ds.offsets[band-1]
        valid=~np.ma.getmaskarray(raw)&np.isfinite(values)
        source_transform=ds.transform @ ds.transform.scale(ds.width/sample_width,ds.height/sample_height)
        bounds=transform_bounds('EPSG:4326','EPSG:3857',*descriptor.bounds)
        ratio=(bounds[2]-bounds[0])/(bounds[3]-bounds[1])
        width=max(1,round(512*min(1,ratio)));height=max(1,round(512*min(1,1/ratio)))
        transform=from_bounds(*bounds,width,height)
        warped=np.full((height,width),NODATA,dtype='float64')
        reproject(np.where(valid,values,NODATA),warped,src_transform=source_transform,src_crs=descriptor.crs,src_nodata=NODATA,
                  dst_transform=transform,dst_crs='EPSG:3857',dst_nodata=NODATA,resampling=Resampling.nearest)
        ok=np.isfinite(warped)
        rgba=np.zeros((height,width,4),dtype='uint8')
        if descriptor.role=='mask':
            rgba[ok&(np.rint(warped)!=0)]=(37,132,235,225)
            return png(rgba)
        if descriptor.role=='classification':
            codes=np.rint(np.where(ok,warped,0)).astype('int64')
            op=descriptor.provenance.get('operation') if isinstance(descriptor.provenance,dict) else None
            if isinstance(op,dict) and op.get('operation')=='change_matrix' and op.get('binary_mode') is True:
                for code in np.unique(codes[ok]).tolist():
                    color=CHANGE_MATRIX_BINARY_RGBA.get(int(code))
                    if color is None:
                        rgb=QUALITATIVE_RGB[int(abs(code)-1)%len(QUALITATIVE_RGB)]
                        color=(*rgb,230)
                    rgba[ok&(codes==code)]=color
                return png(rgba)
            if isinstance(op,dict) and op.get('codebook'):
                for item in op['codebook']:
                    rgb=bytes.fromhex(item['color'][1:])
                    rgba[ok & (codes==item['code'])]=(*rgb,230)
                return png(rgba)
            uniq=np.unique(codes[ok]) if ok.any() else np.array([],dtype='int64')
            has_nonzero=bool(np.any(uniq!=0))
            for code in uniq.tolist():
                if code==0 and has_nonzero:
                    continue
                if code==0:
                    rgba[ok&(codes==0)]=(148,163,184,150)
                else:
                    rgb=QUALITATIVE_RGB[int(abs(code)-1)%len(QUALITATIVE_RGB)]
                    rgba[ok&(codes==code)]=(*rgb,230)
            return png(rgba)
        minimum,maximum=(-1,1) if descriptor.role in ('ndvi','ndwi','mndwi','ndbi') else (descriptor.bands[band-1].minimum or 0,descriptor.bands[band-1].maximum or 1)
        scaled=np.where(ok,np.clip((warped-minimum)/(maximum-minimum if maximum!=minimum else 1),0,1),0)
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
        elif descriptor.role in ('ndwi','mndwi'):
            rgba[:,:,0]=(150*(1-scaled)+35*scaled).astype('uint8')
            rgba[:,:,1]=(130*(1-scaled)+145*scaled).astype('uint8')
            rgba[:,:,2]=(90*(1-scaled)+210*scaled).astype('uint8')
        rgba[:,:,3]=ok.astype('uint8')*255
        return png(rgba)
