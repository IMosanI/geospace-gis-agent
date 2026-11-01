from fastapi.testclient import TestClient
from app.main import app
from app.store import Store
from app.extensions import snapshot, synchronize

client = TestClient(app)


def test_selection_is_atomic_bounded_persistent_and_does_not_touch_projects(isolated_store):
    project = client.post('/v1/projects', json={'name': 'kept'}).json()
    before = client.get('/v1/extensions').json()
    assert len(before['extensions']) == 21
    for invalid in (['unknown'], ['map.globe', 'map.globe'], ['map.wms']):
        assert client.post('/v1/system/extensions', json={'disabled': invalid}).status_code in (409, 422)
        assert client.get('/v1/extensions').json() == before
    changed = client.post('/v1/system/extensions', json={'disabled': ['map.globe', 'map.wms', 'publish.geoserver']}).json()
    assert changed['revision'] == before['revision'] + 1
    assert synchronize(isolated_store, ['map.globe', 'map.wms', 'publish.geoserver']) == changed
    assert snapshot(Store(isolated_store.path, recover_workflows=False)) == changed
    assert client.get('/v1/projects/'+project['id']).json() == project


def test_non_tool_components_gate_new_requests_but_leave_history_and_core_available():
    project = client.post('/v1/projects', json={'name': 'core'}).json()['id']
    root = '/v1/projects/'+project
    disabled = ['data.online','data.stac','data.postgis','map.wms','publish.geoserver','workflow.models','workspace.packages','workspace.drawing']
    assert client.post('/v1/system/extensions',json={'disabled':disabled}).status_code == 200
    for method, path in [('POST',root+'/sources'),('POST',root+'/stac/search'),('POST',root+'/connections'),('POST',root+'/wms/connections'),('POST',root+'/geoserver/connections'),('POST',root+'/models'),('POST',root+'/model-runs'),('POST',root+'/drawings'),('GET',root+'/package'),('POST','/v1/project-packages/import')]:
        response=client.request(method,path,json={})
        assert response.status_code == 409, (path,response.text)
    assert client.get(root).status_code == 200
    assert client.get(root+'/tasks').status_code == 200
    assert client.get(root+'/models').status_code == 200
    assert client.get(root+'/wms/connections').status_code == 200
    assert client.get('/v1/system/status').json()['ready']


def test_legacy_module_discovery_reflects_native_component_selection():
    before = client.get('/v1/modules').json()['modules']
    assert all(value['enabled'] for value in before)
    client.post('/v1/system/extensions', json={'disabled': ['vector.analysis']}).raise_for_status()
    after = client.get('/v1/modules').json()['modules']
    assert next(value for value in after if value['id'] == 'vector.analysis')['enabled'] is False
    assert sum(value['enabled'] for value in after) == len(before)-1
