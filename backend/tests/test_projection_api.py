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
