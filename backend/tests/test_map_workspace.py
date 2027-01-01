import base64
import json

from fastapi.testclient import TestClient
import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from app.main import app


def scene(names=('B08','B02','B04','B03')):
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',width=60,height=40,count=len(names),dtype='uint16',
                      transform=from_origin(333000,2860000,10,10),crs='EPSG:32650') as ds:
            ds.write(np.arange(len(names)*2400,dtype=np.uint16).reshape(len(names),40,60))
            ds.descriptions=names
            ds.scales=(.0001,)*len(names)
            ds.offsets=(-.1,)*len(names)
        return mem.read()


def post(client,path,**kw):
    r=client.post('/v1/'+path,json=kw)
    assert r.is_success,r.text[:300]
    return r.json()


def test_ordinary_and_managed_rgb_copy():
    with TestClient(app) as c:
        data=scene()
        payload=dict(filename='S2B_scene.tif',content_base64=base64.b64encode(data).decode())
        inspected=post(c,'files/inspect',**payload)
        assert inspected['spectral']['rgb']==[3,4,2]
        project=post(c,'projects',name='影像')
        for mode in ('normal','managed'):
            if mode=='normal':
                result=post(c,'files/import',**payload,target_crs='EPSG:3857')
            else:
                session=post(c,'files/uploads',filename=payload['filename'],size=len(data))
                prefix='files/uploads/'+session['id']
                post(c,prefix+'/chunks',offset=0,content_base64=payload['content_base64'])
                assert post(c,prefix+'/inspect')['spectral']['rgb']==[3,4,2]
                result=post(c,prefix+'/finalize',target_crs='EPSG:3857')
            desc=result['descriptor']
            assert desc['crs']=='EPSG:3857' and desc['bands'][0]['offset']==-.1
            assert desc['provenance']['spectral']['roles']['nir']==1
            assert desc['bands'][1]['scale']==.0001
            original=result['original']['id']
            assert desc['provenance']['original_managed']==(mode=='managed')
            url='/v1/rasters/'+original+'/download.tif' if mode=='managed' else '/v1/files/imports/'+original+'/original'
            assert c.get(url).content==data
            saved=post(c,'projects/'+project['id']+'/layers',resource=result['resource'],name='True color')
            style=saved['layers'][-1]['style']['raster']
            assert [style[k] for k in ('red','green','blue')]==[3,4,2]


def test_roles_and_no_ambiguous_sensor_guess():
    with TestClient(app) as c:
        for names,expected in [(('QA60','Green','Red Edge','蓝光','Red'),[5,2,4]),
                               (('B1','B2','B3','B4'),[1,2,3])]:
            item=post(c,'files/inspect',filename='unknown.tif',content_base64=base64.b64encode(scene(names)).decode())
            assert item['spectral']['rgb']==expected
            assert item['spectral']['recognized']==(names[0]=='QA60')


def test_vector_conversion_preserves_source(tmp_path):
    source=json.dumps(dict(type='FeatureCollection', features=[dict(type='Feature',properties={'x':1},
                      geometry=dict(type='Point',coordinates=[114.9,25.8]))])).encode()
    with TestClient(app) as c:
        result=post(c,'files/import',filename='roads.geojson',target_crs='EPSG:32650',content_base64=base64.b64encode(source).decode())
        prefix='/v1/files/imports/'+result['descriptor']['id']
        assert c.get(prefix+'/original').content==source
        import pyogrio
        copy=tmp_path/'copy.gpkg'
        copy.write_bytes(c.get(prefix+'/projected').content)
        assert pyogrio.read_info(copy)['crs']=='EPSG:32650'


def test_multi_pane_isolation_and_cleanup():
    with TestClient(app) as c:
        pid=post(c,'projects',name='对比')['id']
        path='projects/'+pid
        result=post(c,'files/import',filename='scene.tif',content_base64=base64.b64encode(scene()).decode())
        p=post(c,path+'/layers',name='scene',resource=result['resource'])
        layer=p['layers'][0]
        key=layer['id']
        panes=[dict(id='p'+str(i),name='图面',view=p['view'],layers=[dict(layer_id=key,visible=True)]) for i in [1,2]]
        panes[1]['layers'][0]['style_override']={'raster':dict(mode='single',band=1,palette='terrain')}
        ws=dict(panes=panes,layout='columns',active_pane_id='p2',groups=[dict(name='影像',members=[key])])
        r=c.patch('/v1/'+path,json=dict(workspace=ws,revision=p['revision']))
        assert r.is_success,r.text[:300]
        url='/v1/'+path+'/layers/'+key
        images=[c.get(url+'/preview.png?pane=p'+str(i)) for i in (1,2)]
        assert all(r.is_success for r in images) and images[0].content!=images[1].content
        archive=c.get('/v1/'+path+'/package')
        assert archive.is_success
        restored=c.post('/v1/project-packages/import',content=archive.content,
                        headers={'content-type':'application/zip','X-Geospace-Request-Key':'frames-import'})
        assert restored.is_success,restored.text[:300]
        copy=restored.json()['project']
        assert copy['workspace']['panes'][1]['layers'][0]['style_override']['raster']['palette']=='terrain'
        assert copy['workspace']['groups'][0]['members']==[copy['layers'][0]['id']]
        assert copy['layers'][0]['id']!=key
        assert c.patch('/v1/'+path,json=dict(workspace=ws,revision=p['revision'])).status_code==409
        assert c.delete(url+'?revision='+str(r.json()['revision'])).is_success
        restored=c.get('/v1/'+path).json()['workspace']
        assert not any(p['layers'] for p in restored['panes'])
        assert not restored['groups'][0]['members']


def test_failed_projection_can_retry_original_upload(monkeypatch):
    import shutil
    from types import SimpleNamespace
    data=scene()
    with TestClient(app) as c:
        session=post(c,'files/uploads',filename='image.tif',size=len(data))
        prefix='files/uploads/'+session['id']
        post(c,prefix+'/chunks',offset=0,content_base64=base64.b64encode(data).decode())
        # The target grid is valid, but the scratch volume cannot hold it.
        with monkeypatch.context() as disk:
            disk.setattr(shutil,'disk_usage',lambda path:SimpleNamespace(free=512*1024**2))
            r=c.post('/v1/'+prefix+'/finalize',json={'target_crs':'EPSG:3857','resolution':0.001})
        assert r.status_code==507
        assert '空间不足' in r.json()['detail']
        result=post(c,prefix+'/finalize')
        assert result['descriptor']['crs']=='EPSG:32650'
        assert c.get('/v1/rasters/'+result['resource']['id']+'/download.tif').content==data
