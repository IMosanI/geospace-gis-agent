"""Real service/store contracts with controlled upstream bytes, never user data."""
import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.sources import get_online_sources
from app.store import Store
from app.workspace_store import WorkspaceStore
from test_sources import FakeHTTP, discovery, fc, ROOT


@pytest.fixture
def setup(monkeypatch):
    from types import SimpleNamespace
    from app import workspace_api
    monkeypatch.setattr(workspace_api, 'runner_for', lambda store: SimpleNamespace(repository=WorkspaceStore(store)))
    with TestClient(app) as client:
        first = client.post('/v1/projects', json={'name': 'Project A'}).json()['id']
        second = client.post('/v1/projects', json={'name': 'Project B'}).json()['id']
        fake = FakeHTTP([discovery(), fc()])
        app.dependency_overrides[get_online_sources] = lambda: fake.connector
        yield client, first, second, fake
    app.dependency_overrides.pop(get_online_sources, None)


def connect(client, project):
    response = client.post(f'/v1/projects/{project}/sources', json={'name': 'Observations', 'kind': 'ogc_features', 'endpoint': ROOT})
    assert response.status_code == 201, response.text
    return response.json()['id']


def import_data(client, project, source, **patch):
    return client.post(f'/v1/projects/{project}/sources/{source}/import', json={'collection_id': 'obs', 'name': 'Imported features', 'request_key': 'same-request', **patch})


def test_atomic_import_retry_restart_and_compact_references(setup, isolated_store):
    client, first, second, fake = setup
    source = connect(client, first)
    assert len(client.get(f'/v1/projects/{first}/sources').json()['sources']) == 1
    assert client.get(f'/v1/projects/{second}/sources').json() == {'sources': []}
    receipt = import_data(client, first, source)
    assert receipt.status_code == 201, receipt.text
    value = receipt.json()
    assert value['descriptor']['source']['complete'] is True
    assert value['descriptor']['source']['page_count'] == 1
    assert import_data(client, first, source).json() == value
    assert len(fake.calls) == 2  # retry does not hit upstream
    assert import_data(client, first, source, name='different').status_code == 409
    assert import_data(client, second, source).status_code == 404
    restarted = WorkspaceStore(Store(isolated_store.path))
    assert restarted.get_project(first).layers[0].id == value['layer_id']
    references = client.get(f'/v1/projects/{first}/references').json()
    ref = references['references'][0]
    assert ref['resource'] == value['resource']
    assert ref['metadata']['feature_count'] == 1
    assert 'coordinates' not in json.dumps(references)
    selection = {key: ref[key] for key in ('type', 'id', 'version')}
    assert client.post(f'/v1/projects/{first}/references/resolve', json=selection).json() == ref
    assert client.post(f'/v1/projects/{second}/references/resolve', json=selection).status_code == 404
    selection['version'] = 'changed'
    assert client.post(f'/v1/projects/{first}/references/resolve', json=selection).status_code == 409
    project = client.get(f'/v1/projects/{first}').json()
    assert client.delete(f'/v1/projects/{first}/layers/{ref["id"]}?revision={project["revision"]}').status_code == 200
    selection['version'] = ref['version']
    assert client.post(f'/v1/projects/{first}/references/resolve', json=selection).status_code == 404


def test_failed_snapshot_has_no_dataset_or_layer(setup, isolated_store):
    client, first, _, fake = setup
    source = connect(client, first)
    fake.bodies[:] = [fc(numberMatched=10001)]
    response = import_data(client, first, source, max_features=1)
    assert response.status_code >= 400
    assert not isolated_store.list_datasets()
    assert not client.get(f'/v1/projects/{first}').json()['layers']
    with isolated_store._connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM gis_source_imports').fetchone()[0] == 0


def test_online_imports_get_distinct_colors_and_retry_keeps_saved_style(setup):
    client, first, _, fake = setup
    source = connect(client, first)
    receipt = import_data(client, first, source).json()
    fake.bodies.append(fc())
    second = import_data(client, first, source, request_key='second-import')
    assert second.status_code == 201, second.text
    before = client.get(f'/v1/projects/{first}').json()['layers']
    assert len({layer['style']['color'] for layer in before}) == 2
    assert import_data(client, first, source).json() == receipt
    assert client.get(f'/v1/projects/{first}').json()['layers'] == before


@pytest.mark.parametrize('patch', [{'max_features': True}, {'bbox': [1, 2, 0, 3]}, {'unexpected': 'data'}, {'request_key': '../bad'}])
def test_import_rejects_bad_contract_before_fetch(setup, patch):
    client, first, _, fake = setup
    source = connect(client, first)
    assert import_data(client, first, source, **patch).status_code == 422
    assert len(fake.calls) == 1


def test_body_bound_and_missing_project_do_not_connect(setup):
    client, _, _, fake = setup
    assert client.post('/v1/projects/missing/sources', json={'name': 'a', 'kind': 'ogc_features', 'endpoint': ROOT}).status_code == 404
    assert not fake.calls
    first = client.post('/v1/projects', json={'name': 'extra'}).json()['id']
    assert client.post(f'/v1/projects/{first}/sources', content='x' * 8193).status_code == 413
    assert not fake.calls


def test_publish_rollback_at_layer_capacity(setup, isolated_store):
    client, first, _, fake = setup
    source = connect(client, first)
    from app.project_sources import publish, ProjectSourceImport
    from app.data import describe_collection
    from app.workspace_models import LayerRecord, ResourceRef
    from app.registry import ToolError
    repo = WorkspaceStore(isolated_store)
    with isolated_store._connect() as connection:
        project = repo._project(connection, first)
        project.layers = [LayerRecord(id=str(i), project_id=first, name='x', resource=ResourceRef(kind='dataset', id='x', version='x'), created_at=project.created_at) for i in range(100)]
        repo._save_project(connection, project)
    data = ProjectSourceImport(name='full', collection_id='obs', request_key='full')
    with pytest.raises(ToolError, match='100 layers'):
        publish(repo, first, source, data, 'fingerprint', describe_collection('full', fc()), fc())
    assert not isolated_store.list_datasets()


def test_raster_reference_preserves_band_semantics_without_reading_pixels(setup, isolated_store, monkeypatch):
    client, first, _, _ = setup
    import numpy as np
    from rasterio.transform import from_origin
    from app.raster_core import encode, describe
    from app.workspace_models import LayerCreate, ResourceRef
    blob = encode(np.arange(32, dtype='float32').reshape(2, 4, 4), np.ones((2, 4, 4), dtype=bool), from_origin(100, 30, 0.01, 0.01), 'EPSG:4326', names=['red', 'nir'])
    descriptor = describe(blob, 'Synthetic raster', provenance={'kind': 'uploaded_file', 'filename': 'synthetic.tif'})
    isolated_store.save_raster(descriptor, blob)
    repo = WorkspaceStore(isolated_store)
    repo.add_layer(first, LayerCreate(name='Synthetic raster', resource=ResourceRef(kind='raster', id=descriptor.id, version=descriptor.version)))
    monkeypatch.setattr(Store, 'get_raster', lambda *_: pytest.fail('reference catalog must not read raster pixels'))
    result = client.get(f'/v1/projects/{first}/references')
    assert result.status_code == 200, result.text
    ref = result.json()['references'][0]
    assert ref['kind'] == 'raster'
    assert ref['metadata']['count'] == 2
    assert ref['metadata']['bands'][1]['name'] == 'nir'
    assert ref['metadata']['provenance']['filename'] == 'synthetic.tif'
    assert len(result.content) < 5000
    context = client.get(f'/v1/projects/{first}/context')
    assert context.status_code == 200, context.text
    assert context.json()['layers'][0]['descriptor']['count'] == 2


def test_task_result_reference_resolves_only_completed_owned_identity(setup, isolated_store):
    client, first, second, _ = setup
    from app.workspace_models import TaskCreate
    from app.workspace_store import TaskOutputStore
    from app.registry import dispatch
    repo = WorkspaceStore(isolated_store)
    task = repo.create_task(first, TaskCreate(request_key='reference-buffer', tool_id='vector.buffer', input={'coordinate': [114.17, 22.32], 'distance': 500, 'unit': 'm'}))
    running, token = repo.claim_task()
    dispatch(task.request.tool_id, task.request.input, TaskOutputStore(repo, first, task.id, token), task.request.context, persist_failure=True)
    refs = client.get(f'/v1/projects/{first}/references').json()['references']
    result = next(ref for ref in refs if ref['type'] == 'task')
    selection = {key: result[key] for key in ('type', 'id', 'version')}
    assert client.post(f'/v1/projects/{first}/references/resolve', json=selection).json()['artifact_id'] == result['artifact_id']
    assert client.post(f'/v1/projects/{second}/references/resolve', json=selection).status_code == 404
    selection['version'] = 'stale'
    assert client.post(f'/v1/projects/{first}/references/resolve', json=selection).status_code == 409
