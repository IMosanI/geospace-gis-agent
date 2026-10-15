import io
from contextlib import contextmanager
import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from app.stac_pixels import StacPixels
from app.project_stac_api import StacPixelImport
from app.sources import SafeHTTP, Budget
from app.source_support import SourceError
from app.raster_core import opened,band_values
from test_workspace_api import api, repo


def tiff(value, transform=None, size=4):
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',width=size,height=size,count=1,dtype='uint16',crs='EPSG:4326',transform=transform or from_origin(114,23,.01,.01),nodata=0,tiled=True,blockxsize=16,blockysize=16) as ds:
            values=np.full((size,size),value,dtype='uint16'); values[0,0]=0;ds.write(values,1)
        return mem.read()

class HTTP:
    hosts={'example.org'}
    clock=staticmethod(lambda:0)
    def __init__(self,blobs):self.blobs=blobs;self.calls=[]
    def get_binary(self,url,budget,**kwargs):return self.blobs[url.rsplit('/',1)[-1]]
    def get_range(self,url,budget,start,end,**kwargs):
        self.calls.append((start,end));data=self.blobs[url.rsplit('/',1)[-1]];chunk=data[start:end+1];budget.bytes_left-=len(chunk)
        return chunk,len(data),'"stable"'

def record():
    return {'id':'item-record','version':'v1','provider':'https://example.org','collection':'sentinel','item_id':'scene','assets':[{'key':key,'url':'https://example.org/'+key,'common_name':key,'raster_bands':[{'scale':.01,'offset':.1,'nodata':0,'unit':'reflectance'}]} for key in ['red','nir']]}

def request(**kwargs):return StacPixelImport(request_key='retry',name='pixels',asset_keys=['red','nir'],**kwargs)


def test_http_project_search_import_retry_and_foreign_scene(api,repo):
    from app.main import app
    from app.project_stac_api import get_stac_resources
    from app.stac_pixels import get_stac_pixels
    from app.workspace_models import ProjectCreate
    project=repo.create_project(ProjectCreate(name='STAC HTTP'))
    other=repo.create_project(ProjectCreate(name='Foreign'))
    item={**record(),'created_at':'2026-10-15T00:00:00Z'}
    class Catalog:
        def search(self,data):return {'items':[item],'query':data.model_dump(mode='json'),'truncated':False}
    app.dependency_overrides[get_stac_resources]=lambda:Catalog()
    app.dependency_overrides[get_stac_pixels]=lambda:StacPixels(HTTP({'red':tiff(20),'nir':tiff(60)}))
    try:
        root='/v1/projects/'+project.id+'/stac'
        reply=api.post(root+'/search',json={'bbox':[114,22.96,114.04,23]})
        assert reply.status_code==200,reply.text
        assert api.get(root+'/items').json()['items'][0]['id']==item['id']
        payload=request(bbox=(114,22.96,114.04,23)).model_dump(mode='json')
        first=api.post(root+'/'+item['id']+'/import',json=payload)
        assert first.status_code==201,first.text
        repeated=api.post(root+'/'+item['id']+'/import',json=payload)
        assert repeated.json()==first.json()
        assert len(repo.get_project(project.id).layers)==1
        assert api.get('/v1/projects/'+other.id+'/stac/items').json()['items']==[]
        assert api.post('/v1/projects/'+other.id+'/stac/'+item['id']+'/import',json=payload).status_code==404
        assert api.post(root+'/'+item['id']+'/import',json={**payload,'name':'Changed'}).status_code==409
        assert api.post(root+'/'+item['id']+'/import',json={**payload,'bbox':[True,22,115,23]}).status_code==422
        assert api.post(root+'/'+item['id']+'/import',json={**payload,'name':' '}).status_code==422
    finally:
        app.dependency_overrides.pop(get_stac_resources,None)
        app.dependency_overrides.pop(get_stac_pixels,None)

@pytest.mark.parametrize('bbox',[None,(114,22.96,114.04,23)])
def test_real_pixels_calibration_and_nodata(bbox):
    http=HTTP({'red':tiff(20),'nir':tiff(60)})
    descriptor,blob=StacPixels(http).fetch(record(),request(bbox=bbox))
    assert descriptor.count==2
    assert descriptor.bands[0].scale==.01
    assert descriptor.bands[1].offset==.1
    assert descriptor.bands[0].unit=='reflectance'
    with opened(blob) as ds:
        red,valid=band_values(ds,1);nir,nvalid=band_values(ds,2)
        assert not valid[0,0]
        assert np.allclose(((nir-red)/(nir+red))[valid&nvalid],.4)
    assert all(descriptor.provenance['asset_content_hashes'])
    if bbox:assert http.calls

def test_wrong_grid_and_missing_asset():
    http=HTTP({'red':tiff(20),'nir':tiff(60,from_origin(114.01,23,.01,.01))})
    with pytest.raises(SourceError,match='incompatible grids'):StacPixels(http).fetch(record(),request())
    data=request().model_copy(update={'asset_keys':['missing']})
    with pytest.raises(SourceError,match='missing'):StacPixels(http).fetch(record(),data)

def test_aoi_is_bounded():
    http=HTTP({'red':tiff(20),'nir':tiff(60)})
    with pytest.raises(SourceError,match='intersect'):StacPixels(http).fetch(record(),request(bbox=(1,1,2,2)))

class Response(io.BytesIO):
    status=206
    def __init__(self,data,headers):super().__init__(data);self.headers=headers
    def getheader(self,key,default=None):return self.headers.get(key,default)


def test_safe_ranges_reject_private_dns_and_wrong_ranges():
    @contextmanager
    def opener(url,addresses,timeout,headers):yield Response(b'ab',{'Content-Type':'image/tiff','Content-Range':'bytes 1-2/3','ETag':'"stable"'})
    http=SafeHTTP(hosts={'example.org'},resolver=lambda host:['127.0.0.1'],range_opener=opener)
    with pytest.raises(SourceError,match='public'):http.get_range('https://example.org/a',Budget(http,100),0,1)
    http=SafeHTTP(hosts={'example.org'},resolver=lambda host:['8.8.8.8'],range_opener=opener)
    with pytest.raises(SourceError,match='unexpected'):http.get_range('https://example.org/a',Budget(http,100),0,1)


def test_binary_declared_oversize_rejected_before_read():
    @contextmanager
    def opener(url,addresses,timeout):yield Response(b'',{'Content-Type':'image/tiff','Content-Length':'67108865'})
    http=SafeHTTP(hosts={'example.org'},resolver=lambda host:['8.8.8.8'],opener=opener)
    # Binary path requires 200, like an ordinary full-object response.
    Response.status=200
    try:
        with pytest.raises(SourceError,match='byte limit'):http.get_binary('https://example.org/a',Budget(http,128*1024*1024))
    finally:Response.status=206


def test_publication_idempotency_ownership_and_atomic_rollback(tmp_path,monkeypatch):
    import sqlite3
    from app.store import Store
    from app.workspace_store import WorkspaceStore
    from app.workspace_models import ProjectCreate
    from app.project_stac_api import publish,owned_item
    from app.registry import ToolError
    repo=WorkspaceStore(Store(tmp_path/'pixels.sqlite'))
    project=repo.create_project(ProjectCreate(name='Owned'))
    other=repo.create_project(ProjectCreate(name='Other'))
    with repo.store._connect() as c:
        c.execute('CREATE TABLE IF NOT EXISTS gis_project_stac(project_id TEXT NOT NULL,record_id TEXT NOT NULL,PRIMARY KEY(project_id,record_id))')
        c.execute('INSERT INTO gis_project_stac VALUES (?,?)',(project.id,'item-record'))
    descriptor,blob=StacPixels(HTTP({'red':tiff(20),'nir':tiff(60)})).fetch(record(),request())
    first=publish(repo,project.id,'item-record',request(),'fingerprint',descriptor,blob)
    assert publish(repo,project.id,'item-record',request(),'fingerprint',descriptor,blob)==first
    with pytest.raises(ToolError,match='different input'):publish(repo,project.id,'item-record',request(),'changed',descriptor,blob)
    assert len(repo.get_project(project.id).layers)==1
    with pytest.raises(ToolError,match='not found'):owned_item(repo,other.id,'item-record')
    descriptor2,blob2=StacPixels(HTTP({'red':tiff(20),'nir':tiff(60)})).fetch(record(),request())
    def failed(*args):raise sqlite3.OperationalError('injected publication failure')
    monkeypatch.setattr(repo,'_save_project',failed)
    retry=request().model_copy(update={'request_key':'second'})
    with pytest.raises(sqlite3.OperationalError):publish(repo,project.id,'item-record',retry,'second-fingerprint',descriptor2,blob2)
    assert repo.store.get_raster(descriptor2.id) is None
    assert len(repo.get_project(project.id).layers)==1


def test_large_scene_aoi_downloads_only_ranges():
    blob=tiff(20,size=2048)
    http=HTTP({'red':blob,'nir':blob})
    descriptor,result=StacPixels(http).fetch(record(),request(bbox=(114,22.96,114.04,23)))
    assert descriptor.width<=5 and descriptor.height<=5
    assert sum(min(end+1,len(blob))-start for start,end in http.calls)<len(blob)
    assert len(result)<len(blob)


def test_range_verifier_conditions_and_generation_change():
    calls=[]
    @contextmanager
    def opener(url,addresses,timeout,headers):
        calls.append(headers)
        etag='"first"' if len(calls)==1 else '"changed"'
        start=0 if len(calls)==1 else 2
        yield Response(b'ab',{'Content-Type':'image/tiff','Content-Range':f'bytes {start}-{start+1}/4','ETag':etag})
    http=SafeHTTP(hosts={'example.org'},resolver=lambda host:['8.8.8.8'],range_opener=opener)
    budget=Budget(http,100)
    data,total,etag=http.get_range('https://example.org/a',budget,0,1)
    assert etag=='"first"'
    with pytest.raises(SourceError,match='changed'):
        http.get_range('https://example.org/a',budget,2,3,expected_etag=etag)
    assert calls[1]['If-Match']==etag


def test_range_file_clones_share_generation_verifier():
    from app.stac_pixels import RangeFile
    class Mutating(HTTP):
        def get_range(self,url,budget,start,end,**kwargs):
            self.calls.append(kwargs.get('expected_etag'))
            return b'a'*65536,131072,'"first"' if start==0 else '"changed"'
    http=Mutating({})
    stream=RangeFile(http,'https://example.org/a',Budget(http,1000000))
    clone=stream.open('bounded-cog','rb');clone.seek(65536)
    with pytest.raises(SourceError,match='changed'):clone.read(1)
    assert http.calls==[None,'"first"']
    assert stream.state['error'] is not None
