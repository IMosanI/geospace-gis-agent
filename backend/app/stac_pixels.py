"""Download bounded TIFF assets and publish genuine, calibrated local pixels."""
import hashlib
import math
from contextlib import ExitStack

import numpy as np
import rasterio
from rasterio.io import MemoryFile, FilePath
from rasterio.warp import transform_bounds
from rasterio.windows import Window, from_bounds
import io

from . import raster_core
from .sources import SafeHTTP, Budget, checked_url
from .source_support import SourceError
from .json_values import finite_web_number
from .stac_resources import earthsearch_boa_offset_applied

MAX_ASSET_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024


class RangeFile(io.RawIOBase):
    """Read-only seekable COG transport; never hands a URL to GDAL."""
    block_size=65536
    def __init__(self,http,url,budget):
        self.http=http; self.url=url; self.budget=budget; self.position=0; self.cache={}; self.downloaded=0; self.state={"etag":None,"error":None}
        self._block(0)
        self.fs=self; self.path='bounded-cog'; self.mode='rb'
    def open(self,path,mode):
        import copy
        clone=copy.copy(self); clone.position=0; return clone
    def readable(self): return True
    def seekable(self): return True
    def writable(self): return False
    def tell(self): return self.position
    def seek(self,offset,whence=0):
        position=offset if whence==0 else self.position+offset if whence==1 else self.total+offset if whence==2 else -1
        if position<0: raise ValueError('invalid COG seek')
        self.position=position; return position
    def _block(self,index):
        if index not in self.cache:
            if sum(len(value) for value in self.cache.values())+self.block_size>MAX_ASSET_BYTES: raise SourceError('COG asset exceeds download byte budget',413)
            try:
                data,total,etag=self.http.get_range(self.url,self.budget,index*self.block_size,(index+1)*self.block_size-1,expected_etag=self.state['etag'])
                if self.state['etag'] is not None and etag!=self.state['etag']: raise SourceError('COG asset changed during import',409)
                self.state['etag']=etag
            except SourceError as error:
                self.state['error']=error; raise
            if hasattr(self,'total') and self.total!=total: raise SourceError('COG asset length changed during import')
            self.total=total; self.downloaded+=len(data); self.cache[index]=data
        return self.cache[index]
    def read(self,size=-1):
        if size is None or size<0: size=self.total-self.position
        amount=min(size,max(0,self.total-self.position))
        if amount>MAX_ASSET_BYTES: raise SourceError('COG read exceeds memory budget',413)
        parts=[]
        while amount:
            block=self._block(self.position//self.block_size); offset=self.position%self.block_size
            part=block[offset:offset+amount]
            if not part: raise SourceError('COG read returned no bytes')
            parts.append(part); self.position+=len(part); amount-=len(part)
        return b''.join(parts)


class StacPixels:
    def __init__(self, http=None):
        self.http = http or SafeHTTP()

    def fetch(self, record, request):
        assets = {asset['key']: asset for asset in record['assets']}
        selected = []
        for key in request.asset_keys:
            asset = assets.get(key)
            if asset is None or not asset.get('url'):
                raise SourceError('selected STAC asset is missing or has no supported URL', 422)
            checked_url(asset['url'], endpoint=True, hosts=self.http.hosts)
            roles = asset.get('roles', [])
            if any(role in roles for role in ('thumbnail', 'overview')) and 'data' not in roles:
                raise SourceError('thumbnail and overview assets cannot be imported as analysis pixels', 422)
            selected.append(asset)
        budget = Budget(self.http, MAX_TOTAL_BYTES)
        try:
            with ExitStack() as stack, rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_VRT_ENABLE_PYTHON='NO', GDAL_CACHEMAX=16*1024*1024):
                datasets = []; hashes = []; windows=[]; transports=[]
                for asset in selected:
                    if request.bbox is not None:
                        remote=RangeFile(self.http,asset['url'],budget)
                        if remote.read(4) not in (b'II*\x00',b'MM\x00*',b'II+\x00',b'MM\x00+'):
                            raise ValueError('selected asset must be TIFF')
                        remote.seek(0)
                        mem=stack.enter_context(FilePath(remote)); ds=stack.enter_context(mem.open(driver='GTiff'))
                        transports.append(remote)
                        blob=None
                    else:
                        blob = self.http.get_binary(asset['url'], budget, byte_limit=MAX_ASSET_BYTES)
                        if len(blob)>MAX_ASSET_BYTES or blob[:4] not in (b'II*\x00',b'MM\x00*',b'II+\x00',b'MM\x00+'):
                            raise ValueError('selected asset must be a bounded TIFF')
                        raster_core.checked_tiff_blocks(blob)
                        mem = stack.enter_context(MemoryFile(blob)); ds = stack.enter_context(mem.open(driver='GTiff'))
                        transports.append(None)
                    if not 1<=ds.count<=raster_core.MAX_BANDS:
                        raise ValueError('selected TIFF exceeds supported band count')
                    if any(height*width>raster_core.MAX_PIXELS or height*width*np.dtype(dtype).itemsize*ds.count>16*1024*1024 for (height,width),dtype in zip(ds.block_shapes,ds.dtypes)):
                        raise ValueError('selected TIFF decoded blocks exceed memory limits')
                    if ds.crs is None or ds.driver != 'GTiff':
                        raise ValueError('selected TIFF requires a CRS')
                    if len(selected)>1 and ds.count!=1:
                        raise ValueError('multiple selected assets must each contain exactly one band')
                    window=Window(0,0,ds.width,ds.height)
                    if request.bbox is not None:
                        bounds=transform_bounds('EPSG:4326',ds.crs,*request.bbox,densify_pts=21)
                        raw=from_bounds(*bounds,transform=ds.transform)
                        left=max(0,math.floor(raw.col_off)); top=max(0,math.floor(raw.row_off))
                        right=min(ds.width,math.ceil(raw.col_off+raw.width)); bottom=min(ds.height,math.ceil(raw.row_off+raw.height))
                        if right<=left or bottom<=top: raise ValueError('STAC asset does not intersect requested AOI')
                        window=Window(left,top,right-left,bottom-top)
                    if window.width*window.height>raster_core.MAX_PIXELS or window.width*window.height*ds.count>raster_core.MAX_CELLS:
                        raise ValueError('selected TIFF exceeds local raster pixel limits; use a smaller asset')
                    if any(np.dtype(dtype).kind not in 'uif' for dtype in ds.dtypes):
                        raise ValueError('selected TIFF must contain real numeric pixels')
                    if not all(math.isfinite(v) for v in tuple(ds.transform)[:6]) or ds.transform.a*ds.transform.e-ds.transform.b*ds.transform.d==0:
                        raise ValueError('selected TIFF has invalid geotransform')
                    if datasets and (ds.crs!=datasets[0].crs or ds.transform!=datasets[0].transform or ds.shape!=datasets[0].shape):
                        raise ValueError('selected STAC bands have incompatible grids or CRS; resampling is required before import')
                    datasets.append(ds); windows.append(window); hashes.append('sha256:'+hashlib.sha256(blob).hexdigest() if blob is not None else None)
                count=sum(ds.count for ds in datasets); first=datasets[0]; window=windows[0]
                if count*window.width*window.height>raster_core.MAX_CELLS:
                    raise ValueError('combined STAC bands exceed local raster cell limits')
                if count*window.width*window.height*8+65536>raster_core.MAX_RASTER_BYTES:
                    raise ValueError('output TIFF exceeds local byte budget; use a smaller AOI')
                provenance={'kind':'stac_pixels','provider':record['provider'],'collection':record['collection'],'item_id':record['item_id'],
                            'record_id':record['id'],'record_version':record['version'],'asset_keys':request.asset_keys,'asset_content_hashes':hashes,'bbox':request.bbox,'calibration':[]}
                with MemoryFile() as output:
                    with output.open(driver='GTiff',width=int(window.width),height=int(window.height),count=count,dtype='float64',crs=first.crs,transform=first.window_transform(window),nodata=float('nan'),compress='deflate') as dst:
                        scales=[]; offsets=[]; index=0
                        for asset,ds in zip(selected,datasets):
                            for band in range(1,ds.count+1):
                                index+=1
                                rb=asset.get('raster_bands',[]); eb=asset.get('bands',[])
                                metadata=rb[band-1] if len(rb)>=band and isinstance(rb[band-1],dict) else (eb[band-1] if len(eb)>=band and isinstance(eb[band-1],dict) else {})
                                scale = metadata.get('scale',metadata.get('raster:scale',ds.scales[band-1]))
                                declared_offset = metadata.get('offset',metadata.get('raster:offset'))
                                offset = metadata.get('offset',metadata.get('raster:offset',ds.offsets[band-1]))
                                correction = ds.count == 1 and earthsearch_boa_offset_applied(
                                    record['provider'], record['collection'], record.get('earthsearch:boa_offset_applied'),
                                    asset['key'], asset['url'])
                                if correction:
                                    offset = 0.0
                                if not finite_web_number(scale) or not finite_web_number(offset): raise ValueError('invalid STAC band calibration')
                                source=ds.read(band,window=window,masked=True)
                                for transport in transports:
                                    if transport is not None and transport.state['error'] is not None: raise transport.state['error']
                                if source.dtype.kind in 'ui' and source.dtype.itemsize==8 and np.any(np.abs(source.compressed().astype('float64'))>2**53-1): raise ValueError('64-bit pixels exceed exact analysis range')
                                values=source.astype('float64').data; valid=~np.ma.getmaskarray(source)&np.isfinite(values)
                                nodata=metadata.get('nodata',asset.get('nodata') if ds.count==1 else None)
                                if finite_web_number(nodata): valid &= values!=nodata
                                dst.write(np.where(valid,values,np.nan),index)
                                eo=eb[band-1] if len(eb)>=band and isinstance(eb[band-1],dict) else {}
                                label=eo.get('common_name') or eo.get('eo:common_name') or metadata.get('common_name',metadata.get('eo:common_name')) or (asset.get('common_name') if ds.count==1 else None) or ds.descriptions[band-1] or asset['key']+(' '+str(band) if ds.count>1 else '')
                                dst.set_band_description(index,str(label)[:128])
                                unit=metadata.get('unit',asset.get('unit') if ds.count==1 else None) or ds.units[band-1]
                                if unit is not None: dst.set_band_unit(index,str(unit)[:128])
                                scales.append(scale); offsets.append(offset)
                                provenance['calibration'].append({'band':index,'asset_key':asset['key'],'source_band':band,'scale':scale,'offset':offset,'nodata':nodata if finite_web_number(nodata) or nodata=='nan' else None,'header_nodata':ds.nodatavals[band-1] if finite_web_number(ds.nodatavals[band-1]) else None,'unit':unit,
                                    **({'declared_offset':declared_offset if finite_web_number(declared_offset) else None,
                                        'offset_source':'earthsearch_boa_already_applied'} if correction else {})})
                        dst.scales=tuple(scales); dst.offsets=tuple(offsets)
                    from .band_roles import spectral_info
                    with output.open() as calibrated:
                        provenance['spectral']=spectral_info(calibrated,request.name)
                    result=output.read()
                for i,remote in enumerate(transports):
                    if remote is not None:
                        digest=hashlib.sha256()
                        for block_index,block in sorted(remote.cache.items()):
                            digest.update(block_index.to_bytes(8,'big'));digest.update(block)
                        hashes[i]='sha256:'+digest.hexdigest()
                provenance['asset_downloaded_bytes']=[sum(len(block) for block in remote.cache.values()) if remote is not None else None for remote in transports]
                provenance['asset_etags']=[remote.state['etag'] if remote is not None else None for remote in transports]
                provenance['hash_scope']='full_asset' if request.bbox is None else 'downloaded_ranges_indexed_by_64KiB_block'
                budget.check()
                return raster_core.describe(result,request.name,provenance=provenance),result
        except SourceError:
            raise
        except (ValueError, rasterio.errors.RasterioError, OverflowError, TypeError, SystemError) as error:
            for remote in locals().get('transports',[]):
                if remote is not None and remote.state['error'] is not None: raise remote.state['error']
            raise SourceError(str(error),422) from None


def get_stac_pixels():
    return StacPixels()
