"""Project workflow regressions with independent numeric oracles."""
import base64
from io import BytesIO
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pyproj import Transformer
from app.main import app
from app.registry import dispatch
from app.schemas import GeoContext
from app.raster_core import opened,band_values
from app.data import describe_collection
from test_raster_grid import save


def vector(s,xy,kind='Point'):
    fc=dict(type='FeatureCollection',features=[dict(type='Feature',geometry=dict(type=kind,coordinates=p),
            properties=dict(obs=i+1)) for i,p in enumerate(xy)])
    desc=describe_collection('demo',fc)
    s.save_dataset(desc,fc)
    return dict(kind='dataset',id=desc.id)


def tool(s,name,**params):
    rec=dispatch(name,params,s,GeoContext())
    assert rec.status=='succeeded',rec.error
    return s.get_artifact(rec.artifact_id)[0]


def pixels(s,body):
    with opened(s.get_raster(body['raster']['id'])[1]) as ds:
        return band_values(ds,1)


def test_flow_basin(isolated_store):
    s=isolated_store
    dem=np.tile([4.,3.,2.,1.],(4,1))
    src=save(s,dem)
    def run(op,**kwargs):
        out=tool(s,'terrain.hydrology',source=src,elevation_unit='m',operation=op,**kwargs)
        return pixels(s,out)[0]
    np.testing.assert_array_equal(run('direction'),np.tile([1,1,1,0],(4,1)))
    np.testing.assert_array_equal(run('accumulation'),np.tile([1,2,3,4],(4,1)))
    assert run('streams',threshold=3).sum()==8
    basin=run('watershed',outlet_row=1,outlet_col=3)
    assert basin.sum()==4 and basin[1].sum()==4
    dem[1,1]=-7
    src=save(s,dem)
    assert run('fill')[1,1]==2


def test_graph(isolated_store):
    s=isolated_store
    a,b,c=[117,24],[117.01,24],[117.02,24]
    roads=vector(s,[[a,b,c]],'LineString')
    origins=vector(s,[a])
    destinations=vector(s,[b,c])
    result=tool(s,'network.route',source=roads,origins=origins,destinations=destinations,minutes=2)
    rows=result['metadata']['report']['rows']
    assert len(rows)==2 and rows[0]['covered'] and not rows[1]['covered']
    assert 1010<rows[0]['distance_m']<1025 and len(result['features'][1]['geometry']['coordinates'])==3
    blocked=tool(s,'network.route',source=roads,origins=destinations,destinations=origins,direction_field='obs')
    assert not blocked['features'] and not blocked['metadata']['report']['rows'][0]['reachable']


def test_local_statistics(isolated_store):
    s=isolated_store
    src=vector(s,[[117+x,24] for x in [0,.001,.05,.051]])
    params=dict(source=src,field='obs',neighbors=1,permutations=99)
    result=tool(s,'statistics.spatial',**params)
    assert result['metadata']['moran_i']==pytest.approx(.6)
    assert result['features']==tool(s,'statistics.spatial',**params)['features']
    for f in result['features']:
        p=f['properties']
        assert 0<p['gi_p']<=p['gi_q']<=1 and 0<p['lisa_p']<=p['lisa_q']<=1


@pytest.mark.parametrize('method',['idw','tin'])
def test_surface_and_sample(isolated_store,method):
    s=isolated_store
    ref=save(s,np.ones((5,5)))
    tr=Transformer.from_crs(32650,4326,always_xy=True)
    src=vector(s,[list(tr.transform(269050+100*x,2870450-100*y)) for y in [0,4] for x in [0,4]])
    body=tool(s,'raster.interpolate',source=src,field='obs',reference=ref,method=method)
    z,v=pixels(s,body)
    assert v[2,2] and z[2,2]==pytest.approx(2.5,abs=1e-5)
    if method=='idw':
        assert body['metadata']['loocv_rmse']>=body['metadata']['loocv_mae']>0
    multi=save(s,np.stack([np.ones((5,5)),np.full((5,5),3)]))
    output=tool(s,'raster.sample_points',source=src,raster=multi)
    assert [f['properties']['value_2'] for f in output['features']]==[3]*4


@pytest.fixture
def workspace(isolated_store):
    with TestClient(app) as client:
        root='/v1/projects/'+client.post('/v1/projects',json={'name':'Demo'}).json()['id']
        def lib(action,status=200,**body):
            res=client.post(root+'/library',json=dict(action=action,**body))
            assert res.status_code==status,res.text[:300]
            return res.json()
        yield client,root,lib


def test_file_versions_and_scope(workspace):
    api,root,lib=workspace
    for path in ('../data.csv','/home/data.csv','a/../x.csv','C:\\temp.txt','.config/a.md','temp.sh'):
        lib('write',422,path=path,text='bad')
    k='docs/note.md'
    lib('write',path=k,text='first')
    lib('write',409,path=k,text='bad')
    lib('write',path=k,version=1,text='second')
    lib('rollback',path=k,version=2,previous=1)
    assert lib('preview',path=k)['text']=='first'
    assert len(lib('history',path=k)['versions'])==3
    other=api.post('/v1/projects',json={'name':'Other'}).json()['id']
    assert api.post(f'/v1/projects/{other}/library',json=dict(action='preview',path=k)).status_code==404
    lib('trash',409,path=k,version=3)
    lib('trash',path=k,version=3,confirm=True)
    lib('read',404,path=k)
    lib('restore',path=k,version=3,confirm=True)
    assert lib('preview',path=k)['version']==3


def test_table_and_layer_actions(workspace):
    from openpyxl import Workbook
    api,root,lib=workspace
    lib('write',path='stations.csv',text='区域,X,Y\n001,117,24\n002,117.01,24')
    layer=lib('xy',path='stations.csv',x='X',y='Y',source_crs='EPSG:4326')
    assert layer['count']==2
    book=Workbook()
    book.create_sheet('人口')
    for row in [['编号','人口'],['001',35],['001',21],[None,14]]:
        book['人口'].append(row)
    b=BytesIO()
    book.save(b)
    k='数据/population.xlsx'
    lib('write',path=k,content_base64=base64.b64encode(b.getvalue()).decode())
    opts=dict(path=k,sheet='人口')
    assert lib('preview',**opts)['count']==3
    opts.update(revision=layer['revision'],left_key='区域',right_key='编号',layer_id=layer['layer_id'])
    report=lib('join_preview',**opts)
    assert report['matched']==report['unmatched']==report['duplicate_keys']==report['right_nulls']==1
    lib('join',422,**opts)
    out=lib('join',duplicates='expand',**opts)
    assert out['count']==3
    props=api.get(root+'/layers/'+out['layer_id']+'/content').json()['geojson']['features']
    assert [f['properties']['tbl_人口'] for f in props]==[35,21,None]
    ids=[out['layer_id'],layer['layer_id']]
    rev=lib('batch',operation='rename',name='样本',layer_ids=ids,revision=out['revision'])['revision']
    lib('batch',409,operation='remove',layer_ids=ids,revision=rev)
    lib('batch',operation='remove',layer_ids=ids,revision=rev,confirm=True)
    index=lib('list')
    assert len(index['removed'])==2 and not index['layers']
    lib('restore_layer',bin_id=index['removed'][0]['bin_id'],revision=index['revision'])
    assert len(lib('list')['layers'])==1


def test_independent_channels(workspace):
    api,root,lib=workspace
    lib('write',path='p.csv',text='X,Y\n117,24')
    l=lib('xy',path='p.csv',x='X',y='Y',source_crs='EPSG:4326')
    rev=l['revision']
    cmd=dict(revision=rev,steps=[dict(action='layer',layer_id=l['layer_id'],visible=False)])
    assert api.post(root+'/map-plan',json=cmd).status_code==200
    assert api.patch(root,json=dict(revision=rev,view=dict(zoom=6))).status_code==200
    diff=api.get(root+'/sync/'+str(rev)).json()
    assert diff['changed']==['camera'] and 'layers' not in diff
    assert api.post(root+'/map-plan',json=dict(**cmd,mode='apply')).status_code==200
    assert api.post(root+'/map-plan',json=dict(**cmd,mode='apply')).status_code==409
    assert api.get(root).json()['view']['zoom']==6


def test_reverse_only_sink_and_snap(isolated_store):
    s=isolated_store
    a,b=[117,24],[117.01,24]
    path=dict(type='Feature',properties={'direction':-1},geometry=dict(type='LineString',coordinates=[a,b]))
    fc=dict(type='FeatureCollection',features=[path])
    desc=describe_collection('reverse',fc)
    s.save_dataset(desc,fc)
    roads=dict(kind='dataset',id=desc.id)
    origins=vector(s,[b])
    destinations=vector(s,[a,[117,24.03],b])
    result=tool(s,'network.route',source=roads,origins=origins,destinations=destinations,
                direction_field='direction',snap_m=1,mode='service')
    rows=result['metadata']['report']['rows']
    assert [r['status'] for r in rows]==['reachable','outside_snap','reachable']
    assert result['metadata']['covered_destinations']==2 and rows[-1]['minutes']==0
    assert len(result['features'])==1 and result['features'][0]['geometry']['coordinates']==[b,a]


def test_nodata_requires_explicit_choice(isolated_store):
    s=isolated_store
    ref=save(s,[[1,2,-9999,4,5]])
    tr=Transformer.from_crs(32650,4326,always_xy=True)
    sites=vector(s,[list(tr.transform(269050+100*x,2870450)) for x in range(5)])
    sampled=tool(s,'raster.sample_points',source=sites,raster=ref)
    assert sampled['metadata']['report']['rows'][0]['first_band_missing']==1
    desc=describe_collection('sample',sampled)
    s.save_dataset(desc,sampled)
    for name,opts in [('statistics.spatial',dict(neighbors=1)),('raster.interpolate',dict(reference=ref))]:
        params=dict(source=dict(kind='dataset',id=desc.id),field='value_1',**opts)
        failure=dispatch(name,params,s,GeoContext(),persist_failure=True)
        assert failure.status=='failed' and '空值' in failure.error
        meta=tool(s,name,nulls='exclude',**params)['metadata']
        assert meta['excluded_rows']==[3] and meta['samples']==4
        assert meta['report']['rows'][0]['excluded']==1


def test_chinese_delimited_table(workspace):
    api,root,lib=workspace
    data='编号;村名;人数\n001;溪口;35\n002;朝阳;41'.encode('gb18030')
    lib('write',path='普通表.csv',content_base64=base64.b64encode(data).decode())
    report=lib('preview',path='普通表.csv',encoding='gb18030',delimiter=';')
    assert report['preview'][0]==['001','溪口',35]
    assert [c['type'] for c in report['columns']]==['文本','文本','数值']
    assert not lib('list')['layers']


def test_working_directory_sublayers(workspace,tmp_path):
    from test_file_resources import write_points
    api,root,lib=workspace
    file=tmp_path/'survey.gpkg'
    for layer in ('sites','refuges'):
        write_points(file,driver='GPKG',layer=layer)
    path='data/survey.gpkg'
    lib('write',path=path,content_base64=base64.b64encode(file.read_bytes()).decode())
    preview=lib('preview',path=path)
    assert {layer['name'] for layer in preview['layers']}=={'sites','refuges'}
    for layer in preview['layers']:
        lib('import',path=path,layer=layer['name'],version=preview['version'])
    assert {layer['name'] for layer in lib('list')['layers']}=={'sites','refuges'}


def test_working_directory_shp_companions(workspace,tmp_path):
    from test_file_resources import write_points
    api,root,lib=workspace
    write_points(tmp_path/'sites.shp',driver='ESRI Shapefile',layer='sites')
    lib('write',path='unrelated/sites.dbf',content_base64=base64.b64encode(b'different file').decode())
    for part in tmp_path.glob('sites.*'):
        lib('write',path='field/'+part.name,content_base64=base64.b64encode(part.read_bytes()).decode())
    path='field/sites.shp'
    assert lib('preview',path=path)['layers'][0]['feature_count']==2
    result=lib('import',path=path)
    fc=api.get(root+'/layers/'+result['layer_id']+'/content').json()['geojson']
    assert len(fc['features'])==2
    assert fc['features'][0]['geometry']['coordinates']==pytest.approx([114.1694,22.3193],abs=1e-6)
