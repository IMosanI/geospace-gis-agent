"""Project-owned publication, bounded transport and non-destructive retry contracts."""
import base64
import json
from io import BytesIO
import zipfile

import httpx
from pydantic import ValidationError
import pytest

from app.geoserver import storage
from app.geoserver.manager import Manager, shape_source
from app.geoserver.models import Connect, Catalog, ShapefilePublish, WorkspaceCreate, RemoveLayer, endpoint
from app.geoserver.transport import Transport
from app.registry import ToolError
from app.store import Store
from app.workspace_models import ProjectCreate
from app.workspace_store import WorkspaceStore
from test_file_resources import write_points, zip_components


def test_invalid_http_workspace_is_a_safe_client_error(isolated_store):
    from fastapi.testclient import TestClient
    from app.main import app
    repo=WorkspaceStore(isolated_store);project=repo.create_project(ProjectCreate(name='HTTP validation'))
    with TestClient(app) as client:
        response=client.post('/v1/projects/'+project.id+'/geoserver/connections/not-owned/workspaces',json={'request_key':'x','name':'../../bad'})
        assert response.status_code==422
        response=client.post('/v1/projects/'+project.id+'/geoserver/connections',json={'name':'Bad','endpoint':'http://127.0.0.1:18080/geoserver','user':'admin','password':'synthetic-secret','extra':'unsupported'})
        assert response.status_code==422 and 'synthetic-secret' not in response.text


@pytest.mark.parametrize('url', [
    'http://remote.example/geoserver', 'https://not-approved.example/geoserver',
    'https://user:synthetic-secret@maps.example/geoserver',
    'https://maps.example/geoserver?token=synthetic-secret', 'https://maps.example/geoserver#rest',
    'https://maps.example/geoserver/../rest', 'https://maps.example/geoserver/%2e%2e',
    'file:///etc/passwd', '//maps.example/geoserver', 'https://maps.example:99999/geoserver',
    'https://maps.example/geoserver\n',
])
def test_endpoint_rejects_unapproved_hosts_credentials_and_non_root_urls(monkeypatch, url):
    monkeypatch.setenv('GEOSPACE_GEOSERVER_HOSTS', 'localhost,maps.example')
    with pytest.raises(ToolError) as caught: endpoint(url)
    assert 'synthetic-secret' not in str(caught.value)


def test_endpoint_accepts_only_explicit_remote_https_and_loopback_http(monkeypatch):
    monkeypatch.setenv('GEOSPACE_GEOSERVER_HOSTS', 'localhost, maps.example')
    assert endpoint('https://MAPS.EXAMPLE:8443/geoserver/') == 'https://maps.example:8443/geoserver'
    assert endpoint('http://localhost:8080/geoserver') == 'http://localhost:8080/geoserver'


@pytest.mark.parametrize('name', ['../outside', 'roads/other', 'roads:other', 'roads?all', 'roads%2Fother', '.hidden', 'a..b', 'a\\b', 'a\nb'])
def test_names_cannot_escape_fixed_rest_segments(name):
    for model, body in [(WorkspaceCreate, {'request_key': 'name', 'name': name}), (Catalog, {'workspace': name})]:
        with pytest.raises((ValidationError, ToolError)): model.model_validate(body)


def mocked_transport(monkeypatch, handler):
    original = httpx.Client
    options, requests = [], []
    def receive(request):
        requests.append(request)
        return handler(request)
    def client(**kwargs):
        options.append(kwargs)
        return original(transport=httpx.MockTransport(receive), **kwargs)
    monkeypatch.setattr('app.geoserver.transport.httpx.Client', client)
    return Transport({'endpoint': 'http://localhost:8080/geoserver', 'user': 'publisher'}, 'synthetic-secret'), options, requests


@pytest.mark.parametrize('capabilities', [False, True])
def test_transport_never_follows_redirects_or_echoes_upstream_error_bodies(monkeypatch, capabilities):
    def redirect(request):
        return httpx.Response(302, headers={'Location': 'https://other.example/steal'}, text='synthetic-secret private stack trace')
    client, options, requests = mocked_transport(monkeypatch, redirect)
    with pytest.raises(ToolError) as caught:
        client.capabilities() if capabilities else client.request('GET', '/rest/workspaces.json')
    assert len(requests) == 1
    assert all(value['follow_redirects'] is False and value['trust_env'] is False for value in options)
    assert 'synthetic-secret' not in str(caught.value) and 'private stack trace' not in str(caught.value)
    assert requests[0].url.host == 'localhost'


def test_transport_sanitizes_auth_and_connection_errors_and_bounds_responses(monkeypatch):
    client, _, requests = mocked_transport(monkeypatch, lambda request: httpx.Response(401, text='secret-token database DSN'))
    with pytest.raises(ToolError, match='认证失败') as caught: client.request('GET', '/rest/workspaces.json')
    assert 'secret-token' not in str(caught.value)
    def fail(request): raise httpx.ConnectError('synthetic-secret', request=request)
    monkeypatch.undo()
    client, _, _ = mocked_transport(monkeypatch, fail)
    with pytest.raises(ToolError) as caught: client.request('POST', '/rest/workspaces', body={})
    assert 'synthetic-secret' not in str(caught.value) and '同一请求重试' in str(caught.value)
    monkeypatch.undo()
    client, _, _ = mocked_transport(monkeypatch, lambda request: httpx.Response(200, headers={'content-type': 'application/json'}, content=b' ' * (2 * 1024 * 1024 + 1)))
    with pytest.raises(ToolError) as caught: client.request('GET', '/rest/workspaces.json')
    assert caught.value.status_code == 413


@pytest.mark.parametrize('path', ['https://other.example/rest/workspaces', '/rest/../secret', '/rest/workspaces?url=x', '/rest/workspaces#x', '/arbitrary'])
def test_transport_rejects_arbitrary_urls_and_path_injection_before_network(monkeypatch, path):
    client, _, requests = mocked_transport(monkeypatch, lambda request: pytest.fail('unexpected network'))
    with pytest.raises(ToolError): client.request('GET', path)
    assert requests == []


class Fake:
    base = 'http://localhost:8080/geoserver'
    def __init__(self): self.calls, self.handle = [], None
    def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if self.handle: return self.handle(method, path, **kwargs)
        assert (method, path) == ('GET', '/rest/workspaces.json')
        return {'workspaces': {'workspace': []}}


@pytest.fixture
def connected(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name='GeoServer unit fixture'))
    fake = Fake(); manager = Manager(transport=lambda record, password: fake)
    record = manager.connect(repo, project.id, Connect(name='Server', endpoint=fake.base, user='publisher', password='synthetic-secret'))
    fake.calls.clear()
    return repo, project.id, manager, record['id'], fake


def test_connections_are_project_owned_and_passwords_expire_on_restart(connected):
    repo, pid, manager, cid, fake = connected
    other = repo.create_project(ProjectCreate(name='Other project'))
    with pytest.raises(ToolError): manager.client(repo.store, other.id, cid)
    with pytest.raises(ToolError): manager.disconnect(repo, other.id, cid)
    assert manager.connected(cid)
    serialized = json.dumps(manager.connections(repo.store, pid))
    assert 'synthetic-secret' not in serialized and 'password' not in serialized
    reopened = Store(repo.store.path, recover_workflows=False)
    assert storage.get(reopened, cid, pid)['endpoint'] == fake.base
    with pytest.raises(ToolError, match='凭据已失效'): Manager().client(reopened, pid, cid)
    manager.disconnect(repo, pid, cid)
    assert not manager.connected(cid)
    with pytest.raises(ToolError, match='凭据已失效'): manager.client(repo.store, pid, cid)


def test_reconnect_cannot_change_service_or_user_before_network(connected):
    repo, pid, manager, cid, fake = connected
    for body in [dict(endpoint='http://localhost:8081/geoserver', user='publisher'), dict(endpoint=fake.base, user='other')]:
        with pytest.raises(ToolError, match='保持服务与用户身份'):
            manager.connect(repo, pid, Connect(name='Server', password='replacement', **body), cid)
    assert fake.calls == []


def test_directory_uses_fixed_scoped_paths_and_never_follows_advertised_hrefs(connected):
    repo, pid, manager, cid, fake = connected
    def directory(method, path, **kwargs):
        if path == '/rest/workspaces.json': return {'workspaces': {'workspace': [{'name': 'demo', 'href': 'https://other.example/steal'}]}}
        assert path == '/rest/workspaces/demo/layers.json'
        return {'layers': {'layer': [{'name': 'demo:roads', 'href': 'https://other.example/layer'}]}}
    fake.handle = directory
    assert manager.workspaces(repo, pid, cid) == {'workspaces': [{'name': 'demo'}]}
    assert manager.catalog(repo, pid, cid, 'demo')['layers'][0]['name'] == 'roads'
    assert [(method, path) for method, path, _ in fake.calls] == [('GET', '/rest/workspaces.json'), ('GET', '/rest/workspaces/demo/layers.json')]


@pytest.fixture
def shapefile(tmp_path):
    path = tmp_path / 'roads.shp'
    write_points(path, driver='ESRI Shapefile', crs='EPSG:3857')
    return path, zip_components(path)


def shape_data(blob, **changes):
    return ShapefilePublish(request_key='publish-one', workspace='demo', store_name='roads_store', filename='roads.zip', content_base64=base64.b64encode(blob).decode(), **changes)


def test_shapefile_preserves_actual_projected_crs_and_rejects_missing_prj(shapefile):
    path, blob = shapefile
    actual, source = shape_source(shape_data(blob))
    assert actual == blob and source['srs'] == 'EPSG:3857' and source['layer_name'] == 'roads'
    path.with_suffix('.prj').unlink()
    with pytest.raises(ToolError, match='缺少坐标系'): shape_source(shape_data(zip_components(path)))


@pytest.mark.parametrize('name', ['../roads.shp', 'nested/roads.shp', 'C:\\roads.shp'])
def test_shapefile_zip_reuses_root_component_safety(name):
    result = BytesIO()
    with zipfile.ZipFile(result, 'w') as archive:
        for filename in [name, 'roads.shx', 'roads.dbf']: archive.writestr(filename, b'synthetic')
    with pytest.raises(ToolError): shape_source(shape_data(result.getvalue()))


def publish_scenario(fake, blob, failure):
    state = {'store': None, 'feature': False}
    sp = '/rest/workspaces/demo/datastores/roads_store'
    fp = sp + '/featuretypes/roads'
    def publish(method, path, **kwargs):
        if (method, path) == ('GET', '/rest/workspaces/demo.json'): return {'workspace': {'name': 'demo'}}
        if (method, path) == ('GET', sp + '.json'): return {'dataStore': state['store']} if state['store'] else None
        if (method, path) == ('PUT', sp + '/file.shp'):
            assert kwargs['content'] == blob and kwargs['params'] == {'configure': 'none'}
            if failure == 'upload-missing': raise ToolError('上传连接中断，结果未知', 502)
            state['store'] = {'name': 'roads_store', 'type': 'Shapefile', 'connectionParameters': {'entry': [{'@key': 'url', '$': 'file:data/demo/roads_store/roads.shp'}]}}
            if failure == 'upload-created': raise ToolError('上传响应丢失', 502)
            return {}
        if (method, path) == ('GET', fp + '.json'): return {'featureType': {'name': 'roads', 'nativeName': 'roads', 'enabled': True}} if state['feature'] else None
        if (method, path) == ('POST', sp + '/featuretypes'):
            state['feature'] = True
            assert kwargs['body']['featureType']['srs'] == 'EPSG:3857'
            assert kwargs['body']['featureType']['projectionPolicy'] == 'NONE'
            if failure == 'feature': raise ToolError('要素类型发布响应丢失', 502)
            return {}
        if (method, path) == ('GET', '/rest/workspaces/demo/layers/roads.json'): return {'layer': {'enabled': True}} if state['feature'] else None
        pytest.fail('Unexpected request: ' + method + ' ' + path)
    fake.handle = publish
    return state


def test_upload_response_loss_without_confirmed_identity_remains_incomplete(connected, shapefile):
    repo, pid, manager, cid, fake = connected
    _, blob = shapefile; data = shape_data(blob)
    publish_scenario(fake, blob, 'upload-created')
    with pytest.raises(ToolError, match='操作未确认完成'): manager.publish_shapefile(repo, pid, cid, data)
    with pytest.raises(ToolError) as caught: manager.publish_shapefile(repo, pid, cid, data)
    assert caught.value.status_code == 409
    assert sum(method == 'PUT' for method, _, _ in fake.calls) == 1
    assert not any(method == 'POST' for method, _, _ in fake.calls)
    with repo.store._connect() as connection:
        record = json.loads(connection.execute('SELECT record FROM gis_geoserver_operations WHERE project_id=? AND request_key=?', (pid, data.request_key)).fetchone()[0])
    assert record['status'] == 'incomplete' and not record['steps'].get('store_identity')


def test_ambiguous_upload_retry_cannot_take_over_someone_elses_same_name_store(connected, shapefile):
    repo, pid, manager, cid, fake = connected
    _, blob = shapefile; data = shape_data(blob)
    state = publish_scenario(fake, blob, 'upload-missing')
    with pytest.raises(ToolError, match='操作未确认完成'): manager.publish_shapefile(repo, pid, cid, data)
    # A different publisher creates the same name after our unacknowledged upload.
    state['store'] = {'name': 'roads_store', 'type': 'Shapefile', 'connectionParameters': {'entry': [{'@key': 'url', '$': 'file:/other-owner/roads.shp'}]}}
    before = len(fake.calls)
    with pytest.raises(ToolError) as caught: manager.publish_shapefile(repo, pid, cid, data)
    assert caught.value.status_code == 409
    assert all(method == 'GET' for method, _, _ in fake.calls[before:])
    assert sum(method == 'PUT' for method, _, _ in fake.calls) == 1
    assert not state['feature']


def test_confirmed_store_retry_reconciles_feature_response_loss_without_reupload(connected, shapefile):
    repo, pid, manager, cid, fake = connected
    _, blob = shapefile; data = shape_data(blob)
    publish_scenario(fake, blob, 'feature')
    with pytest.raises(ToolError, match='操作未确认完成'): manager.publish_shapefile(repo, pid, cid, data)
    with repo.store._connect() as connection:
        record = json.loads(connection.execute('SELECT record FROM gis_geoserver_operations WHERE project_id=? AND request_key=?', (pid, data.request_key)).fetchone()[0])
    assert record['status'] == 'incomplete' and record['steps'].get('store_identity')
    result = manager.publish_shapefile(repo, pid, cid, data)
    assert result['status'] == 'complete' and result['result']['qualified_name'] == 'demo:roads'
    assert sum(method == 'PUT' for method, _, _ in fake.calls) == 1
    assert sum(method == 'POST' for method, _, _ in fake.calls) == 1
    before = len(fake.calls)
    assert manager.publish_shapefile(repo, pid, cid, data)['reused'] is True
    assert len(fake.calls) == before
    with pytest.raises(ToolError, match='不能用于不同操作'):
        manager.publish_shapefile(repo, pid, cid, data.model_copy(update={'store_name': 'different'}))


def test_confirmed_store_retry_rejects_replaced_public_source_identity(connected, shapefile):
    repo, pid, manager, cid, fake = connected
    _, blob = shapefile; data = shape_data(blob)
    state = publish_scenario(fake, blob, 'feature')
    with pytest.raises(ToolError): manager.publish_shapefile(repo, pid, cid, data)
    state['store']['connectionParameters']['entry'][0]['$'] = 'file:/other-owner/roads.shp'
    state['feature'] = False
    before = len(fake.calls)
    with pytest.raises(ToolError) as caught: manager.publish_shapefile(repo, pid, cid, data)
    assert caught.value.status_code == 409
    assert all(method == 'GET' for method, _, _ in fake.calls[before:])
    assert not state['feature']


def test_first_publish_refuses_preexisting_store_without_writes(connected, shapefile):
    repo, pid, manager, cid, fake = connected
    fake.handle = lambda method, path, **kwargs: {'workspace': {}} if path.endswith('/demo.json') else {'dataStore': {'type': 'Shapefile'}}
    with pytest.raises(ToolError, match='不会覆盖'): manager.publish_shapefile(repo, pid, cid, shape_data(shapefile[1]))
    assert all(method == 'GET' for method, _, _ in fake.calls)


def test_removal_rejects_wrong_confirmation_and_external_resource_href(connected):
    repo, pid, manager, cid, fake = connected
    data = RemoveLayer(request_key='remove', workspace='demo', layer_name='roads', confirm_name='roads')
    with pytest.raises(ToolError, match='完整工作区'): manager.remove_layer(repo, pid, cid, data)
    assert fake.calls == []
    fake.handle = lambda method, path, **kwargs: {'layer': {'resource': {'@class': 'featureType', 'href': 'https://other.example/geoserver/rest/workspaces/demo/datastores/store/featuretypes/roads.json'}}}
    with pytest.raises(ToolError, match='不属于指定服务'): manager.remove_layer(repo, pid, cid, data.model_copy(update={'confirm_name': 'demo:roads'}))
    assert all(method == 'GET' for method, _, _ in fake.calls)


def test_removal_deletes_only_layer_and_feature_type_without_recursive_data_deletion(connected):
    repo, pid, manager, cid, fake = connected
    layer_exists, feature_exists = True, True
    lp, fp = '/rest/workspaces/demo/layers/roads', '/rest/workspaces/demo/datastores/store/featuretypes/roads'
    def remove(method, path, **kwargs):
        nonlocal layer_exists, feature_exists
        if (method, path) == ('GET', lp + '.json'):
            return {'layer': {'resource': {'@class': 'featureType', 'href': fake.base + fp + '.json'}}} if layer_exists else None
        if (method, path) == ('GET', fp + '.json'): return {'featureType': {}} if feature_exists else None
        if method == 'DELETE':
            assert kwargs['params'] == {'recurse': 'false'}
            if path == lp: layer_exists = False
            elif path == fp: feature_exists = False
            else: pytest.fail('must never delete store/data: ' + path)
            return {}
        pytest.fail('Unexpected request: ' + method + ' ' + path)
    fake.handle = remove
    result = manager.remove_layer(repo, pid, cid, RemoveLayer(request_key='remove', workspace='demo', layer_name='roads', confirm_name='demo:roads'))
    assert result['result']['removed'] is True and result['result']['source_data_deleted'] is False
    assert [(method, path) for method, path, _ in fake.calls if method == 'DELETE'] == [('DELETE', lp), ('DELETE', fp)]
