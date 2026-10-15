from io import BytesIO
from contextlib import contextmanager
from urllib.parse import urlsplit, parse_qs
import pytest
from PIL import Image
from app.wms import (parse_capabilities, normalize_endpoint, WmsConnector, WmsResource, WmsTile,
                     WmsSelect, WmsConnect, tile_url, init_wms, get_wms_resource, wms_availability, CAP_BYTES)
from app.wms_api import connect, select_layer, disconnect, tile
from app.sources import SafeHTTP, Budget
from app.source_support import SourceError
from app.registry import ToolError
from app.workspace_store import WorkspaceStore, now
from app.workspace_models import ProjectCreate
from app.store import Store

XML = b'''<WMS_Capabilities version="1.3.0"><Capability><Request><GetMap><Format>image/png</Format><DCPType><OnlineResource href="https://evil.invalid/private"/></DCPType></GetMap></Request><Layer><CRS>EPSG:3857</CRS><CRS>EPSG:4326</CRS><Style><Name>parent</Name></Style><EX_GeographicBoundingBox><westBoundLongitude>-180</westBoundLongitude><southBoundLatitude>-85</southBoundLatitude><eastBoundLongitude>180</eastBoundLongitude><northBoundLatitude>85</northBoundLatitude></EX_GeographicBoundingBox><Layer><Name>demo:states</Name><Title>States</Title><Style><Name>blue</Name></Style></Layer></Layer></Capability></WMS_Capabilities>'''
ENDPOINT = 'https://ahocevar.com/geoserver/wms'


def resource(crs=None, wms_version='1.3.0'):
    return WmsResource(id='r',name='R',version='sha256:x',created_at=now(),connection_id='c',endpoint=ENDPOINT,
                       wms_version=wms_version,layer_name='demo:states',title='States',bounds=None,
                       crs=crs or ['EPSG:3857'],styles=['blue'],provenance={})


def test_capabilities_inheritance_and_fixed_endpoint():
    layers = parse_capabilities(XML, '1.3.0')
    legacy = XML.replace(b'WMS_Capabilities', b'WMT_MS_Capabilities').replace(b'1.3.0', b'1.1.1')
    assert parse_capabilities(b'<!DOCTYPE WMT_MS_Capabilities SYSTEM "https://evil.invalid/wms.dtd">' + legacy, '1.1.1')[0].name == 'demo:states'
    assert layers[0].styles == ['blue', 'parent']
    assert layers[0].bounds == (-180, -85, 180, 85)
    assert layers[0].crs == ['EPSG:3857', 'EPSG:4326']
    assert tile_url(resource(), WmsTile(z=0,x=0,y=0,version='sha256:x')).startswith(ENDPOINT+'?')


@pytest.mark.parametrize('version,code,expected', [('1.3.0','EPSG:4326',[-85.0511287798066,-180,85.0511287798066,180]),('1.1.1','EPSG:4326',[-180,-85.0511287798066,180,85.0511287798066]),('1.3.0','CRS:84',[-180,-85.0511287798066,180,85.0511287798066])])
def test_axis_order(version, code, expected):
    query=parse_qs(urlsplit(tile_url(resource([code],version), WmsTile(z=0,x=0,y=0,version='sha256:x'))).query)
    assert [float(v) for v in query['BBOX'][0].split(',')] == pytest.approx(expected)
    assert query['CRS' if version=='1.3.0' else 'SRS']==[code]


@pytest.mark.parametrize('query', ['?token=secret','?SERVICE=WMS&REQUEST=GetMap','?SERVICE=WMS&service=WMS'])
def test_endpoint_rejects_vendor_and_credentials(query):
    with pytest.raises(SourceError): normalize_endpoint(ENDPOINT+query)
    assert normalize_endpoint(ENDPOINT+'?service=WMS&request=GetCapabilities&version=1.3.0')==ENDPOINT


def test_xml_and_limits():
    with pytest.raises(SourceError): parse_capabilities(b'<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><WMS_Capabilities>&x;</WMS_Capabilities>','1.3.0')
    with pytest.raises(SourceError): parse_capabilities(b' '*(CAP_BYTES+1),'1.3.0')
    with pytest.raises(SourceError): parse_capabilities(XML.replace(b'image/png',b'image/jpeg'),'1.3.0')
    with pytest.raises(SourceError): parse_capabilities(XML.replace(b'<Layer><Name>',b'<Layer><Name>',1).replace(b'</Capability>', b'<Layer><Name>x</Name><CRS>EPSG:3857</CRS></Layer>'*501+b'</Capability>'),'1.3.0')


def test_private_dns_blocked():
    http=SafeHTTP(resolver=lambda host:['127.0.0.1'])
    with pytest.raises(SourceError,match='public addresses'):
        http.get_binary(ENDPOINT,Budget(http,100),allowed_mime=('application/xml',))


class Connector:
    def discover(self, endpoint, version): return ENDPOINT, parse_capabilities(XML,version)
    def tile(self, resource, request): raise AssertionError('must reject before network')


def test_project_selection_atomic_retry_ownership_disconnect(tmp_path):
    repo=WorkspaceStore(Store(tmp_path/'test.sqlite'))
    init_wms(repo)
    p=repo.create_project(ProjectCreate(name='P'))
    other=repo.create_project(ProjectCreate(name='Other'))
    connection=connect(repo,p.id,WmsConnect(name='Demo',endpoint=ENDPOINT),Connector())
    data=WmsSelect(request_key='one',name='States',layer_name='demo:states')
    receipt=select_layer(repo,p.id,connection.id,data)
    assert select_layer(repo,p.id,connection.id,data)==receipt
    assert len(repo.get_project(p.id).layers)==1
    with pytest.raises(ToolError): select_layer(repo,p.id,connection.id,data.model_copy(update={'name':'Changed'}))
    with pytest.raises(ToolError): get_wms_resource(repo,receipt['resource']['id'],other.id)
    with pytest.raises(ToolError): select_layer(repo,p.id,connection.id,data.model_copy(update={'request_key':'bad','layer_name':'unknown'}))
    assert len(repo.get_project(p.id).layers)==1
    disconnect(repo,p.id,connection.id)
    assert wms_availability(repo,receipt['resource']['id'])['status']=='disconnected'
    assert get_wms_resource(repo,receipt['resource']['id']).layer_name=='demo:states'
    with pytest.raises(ToolError,match='disconnected'):
        tile(repo,p.id,receipt['layer_id'],WmsTile(z=0,x=0,y=0,version=receipt['resource']['version']),Connector())


def test_tile_validations_and_png():
    for changes in ({'style':'unlisted'},{'version':'stale'},{'x':1},{'y':1}):
        with pytest.raises(ToolError): tile_url(resource(),WmsTile(z=0,x=0,y=0,version='sha256:x').model_copy(update=changes))
    class HTTP:
        clock=staticmethod(lambda:0)
        def get_binary(self,*args,**kwargs): return self.data
    http=HTTP()
    connector=WmsConnector(http)
    http.data=b'<ServiceException>bad</ServiceException>'
    with pytest.raises(SourceError,match='service exception'):connector.tile(resource(),WmsTile(z=0,x=0,y=0,version='sha256:x'))
    stream=BytesIO(); Image.new('RGBA',(256,256),'red').save(stream,format='PNG'); http.data=stream.getvalue()
    assert connector.tile(resource(),WmsTile(z=0,x=0,y=0,version='sha256:x'))==http.data
    result=connector.tile(resource(['EPSG:4326']),WmsTile(z=0,x=0,y=0,version='sha256:x'))
    assert Image.open(BytesIO(result)).size==(256,256)


def test_publication_failure_rolls_back(tmp_path, monkeypatch):
    repo=WorkspaceStore(Store(tmp_path/'rollback.sqlite'))
    init_wms(repo)
    project=repo.create_project(ProjectCreate(name='P'))
    connection=connect(repo,project.id,WmsConnect(name='Demo',endpoint=ENDPOINT),Connector())
    def fail(*args):
        raise RuntimeError('simulated project write failure')
    monkeypatch.setattr(repo,'_save_project',fail)
    with pytest.raises(RuntimeError):
        select_layer(repo,project.id,connection.id,WmsSelect(request_key='retry',name='States',layer_name='demo:states'))
    with repo.store._connect() as c:
        assert c.execute('SELECT COUNT(*) FROM gis_wms_resources').fetchone()[0]==0
        assert c.execute('SELECT COUNT(*) FROM gis_source_imports').fetchone()[0]==0
    assert repo.get_project(project.id).layers==[]
