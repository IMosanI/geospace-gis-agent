import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.projection_api import projection_info
from app.workspace_models import MapView

@pytest.mark.parametrize('code',['EPSG:4326','EPSG:3857','EPSG:4490','EPSG:32648','EPSG:2263','EPSG:4269'])
def test_local_projection_definition(code):
    response=TestClient(app).get('/v1/crs/'+code)
    assert response.status_code==200
    info=response.json()
    assert info['code']==code and info['proj4'] and info['name'] and len(info['area'])==4
    assert '+proj=' in info['proj4']

@pytest.mark.parametrize('code',['EPSG:999999','EPSG:4978','EPSG:4979','http://example.com/crs','+proj=longlat','EPSG:1'])
def test_display_projection_rejects_unknown_3d_and_arbitrary_inputs(code):
    with pytest.raises(ValueError): projection_info(code)
    with pytest.raises(ValueError): MapView(crs=code)

def test_legacy_views_default_to_mercator_and_custom_crs_preserves_geographic_center():
    view=MapView(center=[-73.99,40.74],zoom=10,basemap='blank')
    assert view.crs=='EPSG:3857'
    value=MapView.model_validate({**view.model_dump(),'crs':'EPSG:2263'})
    assert value.center==view.center and value.crs=='EPSG:2263'

def test_project_display_crs_survives_reload_and_does_not_relabel_resources(tmp_path):
    from app.store import Store
    from app.workspace_store import WorkspaceStore
    from app.workspace_models import ProjectCreate,ProjectUpdate
    store=Store(tmp_path/'gis.sqlite3')
    repo=WorkspaceStore(store);created=repo.create_project(ProjectCreate(name='坐标系工程'))
    updated=repo.update_project(created.id,ProjectUpdate(revision=created.revision,view=MapView(crs='EPSG:32648',basemap='blank')))
    assert updated.view.crs=='EPSG:32648'
    reopened=WorkspaceStore(store).get_project(created.id)
    assert reopened.view==updated.view and reopened.layers==[]

@pytest.mark.parametrize('kind,geographic',[('geographic',True),('projected',False)])
def test_catalog_classifies_real_local_epsg_and_paginates(kind, geographic):
    client=TestClient(app)
    first=client.get('/v1/crs/catalog',params={'kind':kind,'limit':3}).json()
    second=client.get('/v1/crs/catalog',params={'kind':kind,'limit':3,'offset':3}).json()
    assert first['total']>100 and len(first['items'])==3
    assert not set(i['code'] for i in first['items']) & set(i['code'] for i in second['items'])
    assert all(i['geographic']==geographic and len(i['axisUnits'])==2 for i in first['items'])
    assert first['items'][0]['common']
    assert all(i['baseGeographicCrs']['name'] and len(i['area'])==4 for i in first['items'])


def test_catalog_search_and_exact_metadata():
    client=TestClient(app)
    result=client.get('/v1/crs/catalog',params={'kind':'projected','search':'EPSG:2263'}).json()
    assert result['total']==1
    item=result['items'][0]
    assert item['units']=='US survey foot' and item['baseGeographicCrs']['code']=='EPSG:4269'
    assert item['supported'] and item['unsupportedReason'] is None
    assert client.get('/v1/crs/EPSG:2263').json()['baseGeographicCrs']==item['baseGeographicCrs']
    assert client.get('/v1/crs/catalog',params={'kind':'geographic','search':'4979'}).json()['total']==0
    assert client.get('/v1/crs/catalog',params={'kind':'projected','search':'9895'}).json()['total']==0
    assert client.get('/v1/crs/catalog',params={'kind':'projected','search':'wGs 84 uTm zone 48N'}).json()['items'][0]['code']=='EPSG:32648'


@pytest.mark.parametrize('params',[{'kind':'vertical'},{'limit':101},{'limit':0},{'offset':-1}])
def test_catalog_query_validation(params):
    assert TestClient(app).get('/v1/crs/catalog',params=params).status_code==422


def test_catalog_marks_unsupported_definition(monkeypatch):
    import app.projection_api as module
    module.catalog_entry.cache_clear()
    def unsupported(code):
        raise ValueError('此坐标系需要额外转换网格，当前地图显示暂不支持')
    monkeypatch.setattr(module,'projection_info',unsupported)
    item=module.catalog_entry('EPSG:4326')
    assert item['supported'] is False and '转换网格' in item['unsupportedReason']
    module.catalog_entry.cache_clear()


def test_catalog_exposes_projection_method_and_rejects_grad_display():
    client=TestClient(app)
    assert client.get('/v1/crs/EPSG:32648').json()['proj4Method']=='utm'
    item=client.get('/v1/crs/catalog',params={'kind':'geographic','search':'4807'}).json()['items'][0]
    assert item['axisUnits']==['grad','grad']
    assert not item['supported'] and '非度' in item['unsupportedReason']


def test_legacy_persisted_project_defaults_to_2d_camera(tmp_path):
    import json
    from app.store import Store
    from app.workspace_store import WorkspaceStore
    from app.workspace_models import ProjectCreate
    store=Store(tmp_path/'camera.sqlite3');repo=WorkspaceStore(store)
    project=repo.create_project(ProjectCreate(name='旧工程'))
    record=project.model_dump(mode='json')
    for field in ('mode','bearing','pitch','crs'):
        record['view'].pop(field)
    with store._connect() as connection:
        connection.execute('UPDATE gis_projects SET record=? WHERE id=?',(json.dumps(record),project.id))
    reopened=WorkspaceStore(store).get_project(project.id)
    assert reopened.view.mode=='2d' and reopened.view.bearing==0 and reopened.view.pitch==0
    assert reopened.view.crs=='EPSG:3857' and reopened.view.center==project.view.center
    assert repo.list_projects()[0].view==reopened.view


def test_three_dimensional_camera_persists_and_mode_switch_preserves_camera(tmp_path):
    from app.store import Store
    from app.workspace_store import WorkspaceStore
    from app.workspace_models import ProjectCreate,ProjectUpdate
    store=Store(tmp_path/'camera.sqlite3');repo=WorkspaceStore(store)
    project=repo.create_project(ProjectCreate(name='三维工程'))
    view=MapView(center=[120.3,30.5],zoom=11,crs='EPSG:32651',basemap='blank',mode='3d',bearing=-135.5,pitch=65.5)
    updated=repo.update_project(project.id,ProjectUpdate(revision=project.revision,view=view))
    reopened=WorkspaceStore(Store(tmp_path/'camera.sqlite3')).get_project(project.id)
    assert reopened.view==view and reopened.revision==updated.revision
    switched=repo.update_project(project.id,ProjectUpdate(revision=reopened.revision,view=MapView(**{**view.model_dump(),'mode':'2d'})))
    assert switched.view.mode=='2d' and switched.view.bearing==view.bearing and switched.view.pitch==view.pitch


@pytest.mark.parametrize('field,value',[
    ('mode','perspective'),('mode',3),('bearing',-180.01),('bearing',180.01),
    ('bearing',float('inf')),('bearing',float('nan')),('bearing','30'),('bearing',True),
    ('pitch',-0.01),('pitch',85.01),('pitch',float('inf')),('pitch',float('nan')),('pitch','45'),('pitch',False),
])
def test_invalid_camera_states_are_rejected(field,value):
    with pytest.raises(ValueError):
        MapView(**{field:value})


@pytest.mark.parametrize('bearing,pitch',[(-180,0),(180,85)])
def test_camera_inclusive_boundaries(bearing,pitch):
    view=MapView(mode='3d',bearing=bearing,pitch=pitch)
    assert view.bearing==bearing and view.pitch==pitch
