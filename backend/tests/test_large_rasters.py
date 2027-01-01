"""Large uploads retain original bytes; previews never become analysis inputs."""
import base64
import hashlib
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.main import app
from app import large_rasters
from app.raster_core import opened, preview
from app.store import Store


@pytest.fixture
def api():
    with TestClient(app) as client:
        yield client


def tiff_bytes(width=1100,height=1100,crs='EPSG:32648'):
    values=np.arange(width*height,dtype='uint16').reshape(height,width)
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',width=width,height=height,count=1,dtype='uint16',
                crs=crs,transform=from_origin(500000,2500000,30,30),nodata=65535,
                tiled=True,blockxsize=256,blockysize=256,compress='deflate') as ds:
            ds.write(values,1);ds.scales=(.1,);ds.offsets=(-5,);ds.units=('m',)
        return mem.read(),values


def upload(api,blob,filename='large.tif',**start):
    result=api.post('/v1/files/uploads',json={'filename':filename,'size':len(blob),**start})
    assert result.status_code==201,result.text
    id=result.json()['id']
    for offset in range(0,len(blob),512*1024):
        chunk=blob[offset:offset+512*1024]
        reply=api.post('/v1/files/uploads/'+id+'/chunks',json={'offset':offset,'content_base64':base64.b64encode(chunk).decode()})
        assert reply.status_code==200,reply.text
        assert reply.json()['offset']==offset+len(chunk)
    return id


def test_managed_tiff_retains_pixels_calibration_hash_and_bounds_without_full_analysis(api,isolated_store):
    blob,values=tiff_bytes()
    id=upload(api,blob,sha256=hashlib.sha256(blob).hexdigest())
    info=api.post('/v1/files/uploads/'+id+'/inspect').json()
    assert info['width']==info['height']==1100 and info['crs']=='EPSG:32648'
    result=api.post('/v1/files/uploads/'+id+'/finalize',json={'name':'Original elevation'})
    assert result.status_code==201,result.text
    resource=result.json()['resource']
    descriptor,handle=isolated_store.get_raster(resource['id'])
    assert isinstance(handle,large_rasters.ManagedRasterFile)
    assert handle.path.read_bytes()==blob
    assert descriptor.version=='sha256:'+hashlib.sha256(blob).hexdigest()
    assert descriptor.width==descriptor.height==1100
    assert descriptor.bands[0].dtype=='uint16' and descriptor.bands[0].scale==.1 and descriptor.bands[0].offset==-5
    assert descriptor.bands[0].valid_count==-1
    assert descriptor.provenance['full_resolution_analysis_supported'] is True
    assert descriptor.provenance['full_array_conversion_supported'] is False
    assert descriptor.provenance['band_statistics'].startswith('sampled')
    with opened(handle,allow_large=True) as ds:
        assert ds.scales==(.1,) and ds.offsets==(-5,)
        np.testing.assert_array_equal(ds.read(1,window=rasterio.windows.Window(50,70,4,3)),values[70:73,50:54])
    with pytest.raises(ValueError,match='full-resolution.*budget'):
        with opened(handle):
            pytest.fail('large original must not enter the in-memory analysis path')
    png=preview(handle,descriptor)
    assert png.startswith(b'\x89PNG')
    assert api.get('/v1/rasters/'+resource['id']+'/preview.png').status_code==200
    repeated=api.post('/v1/files/uploads/'+id+'/finalize',json={'name':'Ignored retry'})
    assert repeated.json()['resource']==resource
    reloaded=Store(isolated_store.path)
    assert reloaded.get_raster(resource['id'])[1].path.read_bytes()==blob
    assert resource['id'] in [r.id for r in reloaded.list_rasters()]


def test_offsets_are_sequential_identical_retries_are_idempotent_and_cancel_removes_file(api,isolated_store):
    blob,_=tiff_bytes(10,10)
    id=api.post('/v1/files/uploads',json={'filename':'a.tif','size':len(blob)}).json()['id']
    url='/v1/files/uploads/'+id
    part=blob[:32]
    payload={'offset':0,'content_base64':base64.b64encode(part).decode()}
    assert api.post(url+'/chunks',json=payload).json()['offset']==32
    assert api.post(url+'/chunks',json=payload).json()['offset']==32
    assert api.post(url+'/chunks',json={**payload,'content_base64':base64.b64encode(part[:-1]+b'x').decode()}).status_code==409
    assert api.post(url+'/chunks',json={**payload,'offset':33}).status_code==409
    assert api.post(url+'/finalize',json={}).status_code==409
    assert api.delete(url).json()['cancelled'] is True
    assert not large_rasters.upload_path(isolated_store,id).exists()
    assert api.post(url+'/inspect').status_code==404
    assert isolated_store.list_rasters()==[]


@pytest.mark.parametrize('changes',[
    {'filename':'../a.tif'}, {'filename':'a.vrt'}, {'size':large_rasters.MAX_SAFE_OFFSET+1},
    {'server_path':'/tmp/source.tif'}, {'sha256':'wrong'},
])
def test_upload_start_rejects_paths_formats_oversize_and_untrusted_envelopes(api,isolated_store,changes):
    result=api.post('/v1/files/uploads',json={'filename':'a.tif','size':100,**changes})
    assert result.status_code in (413,422)
    assert isolated_store.list_rasters()==[]


def test_checksum_mismatch_cannot_commit_resource(api,isolated_store):
    blob,_=tiff_bytes(10,10)
    id=upload(api,blob,sha256='0'*64)
    response=api.post('/v1/files/uploads/'+id+'/finalize',json={})
    assert response.status_code==422 and 'checksum' in response.json()['detail']
    assert isolated_store.list_rasters()==[]
    assert api.delete('/v1/files/uploads/'+id).status_code==200


def test_missing_source_crs_requires_explicit_assignment_but_keeps_original_bytes(api,isolated_store):
    blob,_=tiff_bytes(10,10,crs=None)
    id=upload(api,blob)
    url='/v1/files/uploads/'+id
    assert api.post(url+'/inspect').json()['crs'] is None
    assert api.post(url+'/finalize',json={}).status_code==422
    result=api.post(url+'/finalize',json={'source_crs':'EPSG:32648'})
    assert result.status_code==201,result.text
    descriptor,handle=isolated_store.get_raster(result.json()['resource']['id'])
    assert handle.path.read_bytes()==blob
    with opened(handle) as ds:
        assert ds.crs.to_epsg()==32648
    assert preview(handle,descriptor).startswith(b'\x89PNG')
    base='/v1/rasters/'+descriptor.id
    corrected=api.get(base+'/download.tif')
    assert corrected.status_code==200
    with rasterio.MemoryFile(corrected.content) as memory, memory.open() as exported, opened(handle) as source:
        assert exported.crs.to_epsg()==32648
        assert exported.transform==source.transform
        np.testing.assert_array_equal(exported.read(),source.read())
    assert api.get(base+'/original.tif').content==blob


def test_tiff_decoded_block_bomb_is_rejected_before_native_open(api,isolated_store,tmp_path,monkeypatch):
    # A declared 2 GiB tile cannot be fed to a native whole-block decoder.
    # Valid Deflate strips (including 4096 x 4096) now use a streaming reader.
    entries=[(256,4,1,4096),(257,4,1,4096),(258,3,1,16),(277,3,1,1),
             (322,4,1,32768),(323,4,1,32768),(324,4,1,8),(325,4,1,1)]
    id=upload(api,metadata_tiff(entries))
    def forbidden(*args,**kwargs):pytest.fail('oversized TIFF block must fail before native open')
    monkeypatch.setattr(large_rasters.rasterio,'open',forbidden)
    response=api.post('/v1/files/uploads/'+id+'/inspect')
    assert response.status_code==422 and 'block' in response.json()['detail']


def test_upload_admission_limit_expired_staging_cleanup_and_signature(api,isolated_store,monkeypatch):
    ids=[]
    for _ in range(4):
        result=api.post('/v1/files/uploads',json={'filename':'a.tif','size':100})
        assert result.status_code==201
        ids.append(result.json()['id'])
    assert api.post('/v1/files/uploads',json={'filename':'a.tif','size':100}).status_code==429
    bad=api.post('/v1/files/uploads/'+ids[0]+'/chunks',json={'offset':0,'content_base64':base64.b64encode(b'not TIFF').decode()})
    assert bad.status_code==422 and 'TIFF' in bad.json()['detail']
    with isolated_store._connect() as connection:
        connection.execute('UPDATE file_uploads SET created_at=0')
    next_upload=api.post('/v1/files/uploads',json={'filename':'a.tif','size':100})
    assert next_upload.status_code==201
    assert all(not large_rasters.upload_path(isolated_store,id).exists() for id in ids)


def test_truncated_or_oversized_chunks_cannot_commit(api,isolated_store):
    id=api.post('/v1/files/uploads',json={'filename':'a.tif','size':20}).json()['id']
    url='/v1/files/uploads/'+id
    assert api.post(url+'/chunks',json={'offset':0,'content_base64':'not-base64!'}).status_code==422
    assert api.post(url+'/chunks',json={'offset':0,'content_base64':base64.b64encode(b'II*'+bytes([0])+b'x'*20).decode()}).status_code==413
    chunk=b'II*'+bytes([0])+bytes(16)
    assert api.post(url+'/chunks',json={'offset':0,'content_base64':base64.b64encode(chunk).decode()}).status_code==200
    response=api.post(url+'/inspect')
    assert response.status_code==422
    assert isolated_store.list_rasters()==[]

def test_ttl_snapshot_does_not_delete_a_session_refreshed_before_lock(api,isolated_store,monkeypatch):
    from contextlib import contextmanager
    import time
    id=api.post('/v1/files/uploads',json={'filename':'a.tif','size':100}).json()['id']
    with isolated_store._connect() as connection:
        connection.execute('UPDATE file_uploads SET created_at=0 WHERE id=?',(id,))
    actual_lock=large_rasters.session_lock
    refreshed=False
    @contextmanager
    def lock_after_append(store,session_id):
        nonlocal refreshed
        if session_id==id and not refreshed:
            # Model an append finishing between the expired-ID snapshot and
            # acquisition of the cleanup lock.
            with store._connect() as connection:
                connection.execute('UPDATE file_uploads SET created_at=? WHERE id=?',(time.time(),id))
            refreshed=True
        with actual_lock(store,session_id):
            yield
    monkeypatch.setattr(large_rasters,'session_lock',lock_after_append)
    result=api.post('/v1/files/uploads',json={'filename':'b.tif','size':100})
    assert result.status_code==201,result.text
    assert refreshed
    assert large_rasters.required_session(isolated_store,id)['created_at']>0
    assert large_rasters.upload_path(isolated_store,id).exists()


def test_ttl_reaps_only_old_unregistered_parts(api,isolated_store):
    import os,time
    active=api.post('/v1/files/uploads',json={'filename':'a.tif','size':100}).json()['id']
    active_path=large_rasters.upload_path(isolated_store,active)
    old_orphan=large_rasters.upload_path(isolated_store,'a'*32);old_orphan.write_bytes(b'old orphan')
    recent_orphan=large_rasters.upload_path(isolated_store,'b'*32);recent_orphan.write_bytes(b'recent orphan')
    old=time.time()-large_rasters.UPLOAD_TTL-60
    os.utime(old_orphan,(old,old))
    # Old file mtime alone must never override a live registered session.
    os.utime(active_path,(old,old))
    result=api.post('/v1/files/uploads',json={'filename':'b.tif','size':100})
    assert result.status_code==201,result.text
    assert not old_orphan.exists()
    assert recent_orphan.exists() and active_path.exists()
    assert large_rasters.required_session(isolated_store,active)

def metadata_tiff(entries):
    import struct
    header=b'II*'+bytes([0])+struct.pack('<I',8)
    directory=struct.pack('<H',len(entries))+b''.join(struct.pack('<HHII',*entry) for entry in sorted(entries))+struct.pack('<I',0)
    return header+directory


@pytest.mark.parametrize('layout,message', [
    ('huge_advertised_array','metadata limit'),
    ('huge_block_layout','block count'),
    ('table_outside_file','array exceeds file bounds'),
    ('mismatched_count','offset/count tables'),
    ('block_outside_file','compressed block'),
])
def test_malicious_tiff_block_tables_fail_before_gdal(api,isolated_store,monkeypatch,layout,message):
    entries=[(256,4,1,1),(257,4,1,1),(258,3,1,8),(277,3,1,1),(278,4,1,1),(273,4,1,8),(279,4,1,1)]
    if layout=='huge_advertised_array':
        entries=[(tag,kind,4_294_967_295 if tag in (273,279) else length,4_294_967_295 if tag==257 else value) for tag,kind,length,value in entries]
    elif layout=='huge_block_layout':
        entries=[(tag,kind,length,4_294_967_295 if tag==257 else value) for tag,kind,length,value in entries]
    elif layout=='table_outside_file':
        entries=[(tag,kind,10 if tag in (273,279) else length,90 if tag in (273,279) else value) for tag,kind,length,value in entries]
    elif layout=='mismatched_count':
        entries=[(tag,kind,length,2 if tag==257 else value) for tag,kind,length,value in entries]
    elif layout=='block_outside_file':
        entries=[(tag,kind,length,1000 if tag==273 else value) for tag,kind,length,value in entries]
    blob=metadata_tiff(entries)
    if layout=='huge_advertised_array':
        assert len(blob)==98
    id=upload(api,blob)
    def forbidden(*args,**kwargs):pytest.fail('hostile TIFF metadata must not reach GDAL')
    monkeypatch.setattr(large_rasters.rasterio,'open',forbidden)
    result=api.post('/v1/files/uploads/'+id+'/inspect')
    assert result.status_code==422,result.text
    assert message in result.json()['detail']

@pytest.mark.parametrize('dtype,value',[('int64',2**53+1),('int64',-(2**53+1)),('uint64',2**53+1)])
def test_managed_original_64bit_pixels_display_but_cannot_silently_lose_analysis_precision(api,isolated_store,dtype,value):
    from app.raster_core import band_values
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',width=1,height=1,count=1,dtype=dtype,
                crs='EPSG:32648',transform=from_origin(500000,2500000,30,30)) as ds:
            ds.write(np.array([[value]],dtype=dtype),1)
        blob=mem.read()
    id=upload(api,blob)
    imported=api.post('/v1/files/uploads/'+id+'/finalize',json={})
    assert imported.status_code==201,imported.text
    descriptor,handle=isolated_store.get_raster(imported.json()['resource']['id'])
    assert handle.path.read_bytes()==blob
    assert 'may be approximate' in descriptor.provenance['band_statistics']
    with opened(handle) as ds:
        assert int(ds.read(1)[0,0])==value
        with pytest.raises(ValueError,match='exact float64 analysis range'):
            band_values(ds,1)
    assert api.get('/v1/rasters/'+descriptor.id+'/preview.png').status_code==200
    response=api.post('/v1/runs',json={'tool_id':'raster.clip','input':{'source':{'kind':'raster','id':descriptor.id},'bbox':descriptor.bounds}})
    assert response.status_code==422 and 'exact float64 analysis range' in response.text


def test_small_crop_from_large_original_reads_only_a_bounded_window_and_preserves_grid(api,isolated_store,monkeypatch):
    from contextlib import contextmanager
    from app import raster_tools
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window
    blob,values=tiff_bytes()
    upload_id=upload(api,blob)
    imported=api.post('/v1/files/uploads/'+upload_id+'/finalize',json={}).json()
    ref=imported['resource']
    _,handle=isolated_store.get_raster(ref['id'])
    with opened(handle,allow_large=True) as ds:
        bbox=transform_bounds(ds.crs,'EPSG:4326',*rasterio.windows.bounds(Window(630,59,12,3),ds.transform),densify_pts=21)
    windows=[]
    real_opened=raster_tools.opened
    @contextmanager
    def tracked(*args,**kwargs):
        with real_opened(*args,**kwargs) as ds:
            class Reader:
                def __getattr__(self,key):return getattr(ds,key)
                def read(self,*args,**kwargs):
                    assert 'window' in kwargs,'crop must never read the full large source'
                    windows.append(kwargs['window'])
                    return ds.read(*args,**kwargs)
            yield Reader()
    monkeypatch.setattr(raster_tools,'opened',tracked)
    response=api.post('/v1/runs',json={'tool_id':'raster.clip','input':{'source':{'kind':'raster','id':ref['id']},'band':1,'bbox':bbox}})
    assert response.status_code==201,response.text
    record=response.json();assert record['status']=='succeeded',record
    result=isolated_store.get_artifact(record['artifact_id'])[0]
    assert len(windows)==1
    window=windows[0];assert window.width*window.height<128
    _,crop=isolated_store.get_raster(result['raster']['id'])
    with real_opened(crop) as ds:
        assert ds.crs.to_epsg()==32648
        assert ds.res==(30,30) and ds.scales==(1,) and ds.offsets==(0,)
        x,y=int(window.col_off),int(window.row_off)
        expected=values[y:y+int(window.height),x:x+int(window.width)]*.1-5
        mask=values[y:y+int(window.height),x:x+int(window.width)]==65535
        assert mask.any()
        np.testing.assert_array_equal(np.isnan(ds.read(1)),mask)
        np.testing.assert_allclose(ds.read(1)[~mask],expected[~mask])
    assert record['tool_version']=='1.1.0'
    assert handle.path.read_bytes()==blob
    # The whole original is tiled, while the source stays untouched.
    with real_opened(handle,allow_large=True) as ds:
        whole=transform_bounds(ds.crs,'EPSG:4326',*ds.bounds,densify_pts=21)
    windows.clear()
    response=api.post('/v1/runs',json={'tool_id':'raster.clip','input':{'source':ref,'bbox':whole}})
    assert response.status_code==201,response.text
    assert len(windows)>1 and max(w.width*w.height for w in windows)<=512**2
    body=isolated_store.get_artifact(response.json()['artifact_id'])[0]
    desc,crop=isolated_store.get_raster(body['raster']['id'])
    assert isinstance(crop,large_rasters.ManagedRasterFile)
    assert desc.bands[0].valid_count==int((values!=65535).sum())
    with real_opened(crop,allow_large=True) as ds:
        expected=np.where(values==65535,np.nan,values*.1-5).astype('float32')
        np.testing.assert_array_equal(ds.read(1),expected)
    assert handle.path.read_bytes()==blob


def test_managed_dem_whole_strip_without_crs_roundtrips(api,isolated_store,tmp_path):
    # One 21 MiB strip, representative of exported municipal elevation data.
    path=tmp_path/'dem.tif'
    values=np.full((3584,3072),-32768,dtype='int16')
    values[200:-200,200:-200]=np.arange(2672,dtype='int16')+381
    with rasterio.open(path,'w',driver='GTiff',width=3072,height=3584,count=1,
            dtype='int16',nodata=-32768,transform=from_origin(103,30,.0002,.0002),
            blockysize=3584,compress='deflate') as ds:
        ds.write(values,1)
    with rasterio.open(path) as ds:
        assert ds.block_shapes == [(3584,3072)]
    blob=path.read_bytes()
    url='/v1/files/uploads/'+upload(api,blob,'dem.tif')
    info=api.post(url+'/inspect').json()
    assert info['crs'] is None and info['source_bounds']==pytest.approx([103,29.2832,103.6144,30])
    assert api.post(url+'/finalize',json={}).status_code==422
    result=api.post(url+'/finalize',json={'source_crs':'EPSG:4326'})
    assert result.status_code==201,result.text
    descriptor,handle=isolated_store.get_raster(result.json()['resource']['id'])
    assert handle.path.read_bytes()==blob
    assert descriptor.bands[0].nodata==-32768 and descriptor.crs=='EPSG:4326'
    assert descriptor.provenance['full_resolution_analysis_supported'] is True
    assert descriptor.provenance['full_array_conversion_supported'] is False
    assert preview(handle,descriptor).startswith(b'\x89PNG')


@pytest.mark.parametrize('compression,predictor', [('deflate',1),('deflate',2),('lzw',2),('none',1)])
def test_auto_tile_keeps_values_and_cleans_cache(api,isolated_store,tmp_path,compression,predictor):
    from app.tiff_working_copy import cache_path
    path=tmp_path/'long.tif'
    width,height=(4096,4096) if compression=='deflate' else (1300,1701)
    values=(np.arange(width*height,dtype='uint16')%1009).reshape(height,width)
    with rasterio.open(path,'w',driver='GTiff',width=width,height=height,count=1,
            dtype='uint16',crs='EPSG:4326',nodata=65535,transform=from_origin(101,30,.001,.001),
            blockysize=height if compression=='deflate' else 1050,compress=compression,predictor=predictor) as ds:
        ds.write(values,1)
        ds.set_band_description(1,'Elevation')
        ds.set_band_unit(1,'m')
        ds.scales=(.5,)
        ds.offsets=(-1,)
    blob=path.read_bytes()
    id=upload(api,blob)
    stage=large_rasters.upload_path(isolated_store,id)
    url='/v1/files/uploads/'+id
    response=api.post(url+'/inspect')
    assert response.status_code==200,response.text
    assert response.json()['auto_tiled'] and cache_path(stage).exists()
    result=api.post(url+'/finalize',json={})
    assert result.status_code==201,result.text
    descriptor,handle=isolated_store.get_raster(result.json()['resource']['id'])
    assert handle.path.read_bytes()==blob and not cache_path(stage).exists()
    with opened(handle,allow_large=True) as ds:
        assert ds.block_shapes==[(256,256)]
        assert ds.descriptions==('Elevation',) and ds.units==('m',)
        assert ds.scales==(.5,) and ds.offsets==(-1,) and ds.nodata==65535
        np.testing.assert_array_equal(ds.read(1),values)
    assert preview(handle,descriptor).startswith(b'\x89PNG')
    id=upload(api,blob)
    stage=large_rasters.upload_path(isolated_store,id)
    url='/v1/files/uploads/'+id
    assert api.post(url+'/inspect').status_code==200
    assert api.delete(url).status_code==200 and not cache_path(stage).exists()


def test_overlong_or_truncated_deflate_strip_never_reaches_cache():
    import zlib,io
    from app.tiff_working_copy import _rows
    for blob in (zlib.compress(bytes(5000000)),zlib.compress(bytes(1024))[:-1]):
        with pytest.raises(ValueError):
            list(_rows(io.BytesIO(blob),0,len(blob),True,32,32))


def _large_run(store, tool, source, **params):
    from app.registry import dispatch
    from app.schemas import GeoContext
    record = dispatch(tool, {'source':source, **params}, store, GeoContext())
    return store.get_artifact(record.artifact_id)[0]


def _managed_grid(api, values):
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',width=values.shape[1],height=values.shape[0],count=1,dtype='int16',
                      crs='EPSG:32648',transform=from_origin(500000,3300000,30,30),nodata=-32768,
                      tiled=True,blockxsize=256,blockysize=256,compress='deflate') as ds:
            ds.write(values,1)
            ds.units=('m',)
        upload_id=upload(api,mem.read())
    response=api.post('/v1/files/uploads/'+upload_id+'/finalize',json={})
    assert response.status_code==201,response.text
    return response.json()['resource']


def _output_grid(store, body):
    desc,blob=store.get_raster(body['raster']['id'])
    assert isinstance(blob,large_rasters.ManagedRasterFile)
    with opened(blob,allow_large=True) as ds:
        assert ds.crs.to_epsg()==32648
        values=ds.read(1)
        assert np.isfinite(values).sum()==desc.bands[0].valid_count
        return values


def test_windowed_dem_derivatives_and_followup_tools(api,isolated_store):
    # Last tile has just one row/column. NoData straddles both internal axes.
    rows,cols=np.indices((1025,1025),dtype='int16')
    values=rows*3+cols*4
    values[512,512]=-32768
    src=_managed_grid(api,values)
    def run(tool,source=src,**params):
        return _large_run(isolated_store,tool,source,**params)
    info=run('terrain.describe',elevation_unit='m')['metadata']['elevation_statistics_m']
    assert info['valid_count']==values.size-1
    assert info['mean']==pytest.approx(values[values!=-32768].mean())
    valid=values!=-32768
    valid[511:514,512]=False
    valid[512,511:514]=False
    for tool,expected in [('slope',np.degrees(np.arctan(5/30))),
                          ('aspect',np.degrees(np.arctan2(-4,3))%360),
                          ('hillshade',np.floor(1+254*(7/60+np.sqrt(.5))/np.sqrt(1+(5/30)**2)))]:
        result=run('terrain.'+tool,elevation_unit='m')
        data=_output_grid(isolated_store,result)
        np.testing.assert_array_equal(np.isfinite(data),valid)
        np.testing.assert_allclose(data[valid],expected,rtol=1e-6)
        assert result['metadata']['excluded_count']==5
        assert result['metadata']['source_valid_count']==values.size-1
        if tool=='slope':
            derivative={'kind':'raster','id':result['raster']['id']}
            mask=run('raster.threshold',source=derivative,minimum=0,maximum=10)
            stats=run('raster.stats',source={'kind':'raster','id':mask['raster']['id']})['metadata']
            assert stats['selected_count']==stats['valid_count']==valid.sum()
            assert stats['invalid_count']==5
    result=run('raster.calculator',expression='B1 * 2')
    np.testing.assert_array_equal(_output_grid(isolated_store,result),np.where(values==-32768,np.nan,values*2))
    result=run('raster.focal',statistic='mean',window_size=3)
    assert _output_grid(isolated_store,result)[512,512]==pytest.approx(512*7)
    result=run('raster.align',reference=src)
    np.testing.assert_array_equal(_output_grid(isolated_store,result),np.where(values==-32768,np.nan,values))
    result=run('raster.align',grid=dict(crs='EPSG:32648',bounds=[500000,3269280,530720,3300000],cell_size=60),
               resampling='average',minimum_valid_coverage=1.)
    actual=_output_grid(isolated_store,result)
    assert actual[0,0]==pytest.approx(3.5)
    assert np.isnan(actual[256,256])
    assert actual[-1,-1]==pytest.approx(1022.5*7)


def test_large_hydrology_preserves_flow_across_tiles(api,isolated_store):
    # Larger than the former 2,000,000-cell cap, with a path across four seams.
    values=np.full((1025,2049),-32768,dtype='int16')
    values[512]=np.arange(2049,0,-1,dtype='int16')
    src=_managed_grid(api,values)
    for op,params in [('accumulation',{}),('watershed',dict(outlet_row=512,outlet_col=1536))]:
        body=_large_run(isolated_store,'terrain.hydrology',src,elevation_unit='m',operation=op,**params)
        data=_output_grid(isolated_store,body)
        assert np.isfinite(data).sum()==2049
        if op=='accumulation':
            np.testing.assert_array_equal(data[512],np.arange(1,2050))
        else:
            np.testing.assert_array_equal(data[512],np.arange(2049)<=1536)
            assert body['metadata']['upstream_cells']==1537


def test_large_output_rollback_removes_unpublished_file(api,isolated_store,monkeypatch):
    source=_managed_grid(api,np.ones((1025,1025),dtype='int16'))
    directory=isolated_store.path.parent/'rasters'
    original=set(directory.glob('*.tif'))
    save=isolated_store._save_run_in
    def fail(*a,**kw):
        save(*a,**kw)
        raise RuntimeError('rollback')
    monkeypatch.setattr(isolated_store,'_save_run_in',fail)
    with pytest.raises(RuntimeError,match='rollback'):
        _large_run(isolated_store,'terrain.slope',source,elevation_unit='m')
    assert set(directory.glob('*.tif'))==original
    with isolated_store._connect() as c:
        assert c.execute('SELECT id FROM managed_rasters').fetchall()==[(source['id'],)]
