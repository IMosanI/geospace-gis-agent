"""Browser results are isolated, version-fenced, atomic and explicitly client-computed."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import workspace_api
from app.browser_results import BrowserResult, publish
from app.data import describe_collection
from app.main import app
from app.workspace_models import LayerCreate, ProjectCreate, ResourceRef, LayerUpdate
from app.workspace_store import WorkspaceStore


@pytest.fixture
def setup(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api, 'runner_for', lambda store: SimpleNamespace(repository=repo))
    project = repo.create_project(ProjectCreate(name='Browser synthetic'))
    body = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [114.17, 22.32]}, 'properties': {'n': 0}, 'id': 'p'}]}
    d = describe_collection('Synthetic', body); isolated_store.save_dataset(d, body)
    project = repo.add_layer(project.id, LayerCreate(name='Synthetic', resource=ResourceRef(kind='dataset', id=d.id, version=d.version)))
    layer = project.layers[0]
    payload = {'request': {'request_key': 'browser-key', 'tool_id': 'vector.query', 'implementation_id': 'browser-jsts', 'input': {'source': {'kind': 'dataset', 'id': d.id}, 'field': 'n', 'operator': 'eq', 'value': 0}, 'output_name': 'Browser output'},
               'engine_version': '1.0.0', 'tool_version': '2.1.0', 'sources': {'source': {'layer_id': layer.id, 'resource': layer.resource.model_dump()}}, 'geojson': body}
    with TestClient(app) as client:
        yield repo, project, payload, client


def counts(repo):
    with repo.store._connect() as c:
        return tuple(c.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0] for table in ('gis_tasks', 'runs', 'artifacts', 'gis_task_events'))


def test_browser_result_has_atomic_task_run_layer_and_explicit_provenance(setup, monkeypatch):
    repo, project, payload, client = setup
    monkeypatch.setattr('app.registry.dispatch', lambda *a, **kw: pytest.fail('browser results must not dispatch'))
    response = client.post(f'/v1/projects/{project.id}/browser-results', json=payload)
    assert response.status_code == 201, response.text
    task = response.json(); assert task['status'] == 'succeeded'
    artifact = repo.store.get_artifact(task['artifact_id'])[0]
    execution = artifact['metadata']['execution']
    assert execution['location'] == 'browser'
    assert execution['validation'] == 'client_computed_structurally_validated'
    assert execution['sources'][0]['resource_version'] == project.layers[0].resource.version
    assert repo.store.get_run(task['run_id']).implementation_id == 'browser-jsts'
    assert len(repo.get_project(project.id).layers) == 2
    assert len({layer.style.color for layer in repo.get_project(project.id).layers}) == 2
    assert counts(repo) == (1, 1, 1, 1)
    assert repo.claim_task() is None
    assert client.get(f'/v1/projects/{project.id}/layers/{task["output_layer_id"]}/content').json()['geojson']['features'][0]['id'] == 'p'


def test_browser_retry_is_idempotent_and_different_payload_is_conflict(setup):
    repo, project, payload, client = setup
    url = f'/v1/projects/{project.id}/browser-results'
    first = client.post(url, json=payload).json()
    assert client.post(url, json=payload).json()['id'] == first['id']
    changed = deepcopy(payload); changed['request']['output_name'] = 'Other'
    assert client.post(url, json=changed).status_code == 409
    assert counts(repo) == (1, 1, 1, 1)


def test_concurrent_browser_publication_commits_once(setup):
    repo, project, payload, client = setup
    with ThreadPoolExecutor(max_workers=2) as executor:
        replies = list(executor.map(lambda _: publish(repo, project.id, BrowserResult.model_validate(payload)), range(2)))
    assert replies[0].id == replies[1].id
    assert counts(repo) == (1, 1, 1, 1)


@pytest.mark.parametrize('mutation,status', [
    (lambda p: p['sources']['source'].update(layer_id='foreign'), 409),
    (lambda p: p['sources']['source']['resource'].update(version='stale'), 409),
    (lambda p: p['request']['input']['source'].update(id='foreign'), 409),
    (lambda p: p.update(engine_version='future'), 409),
    (lambda p: p.update(tool_version='future'), 409),
    (lambda p: p['request'].update(implementation_id='qgis'), 409),
    (lambda p: p['sources'].update(other=p['sources']['source']), 422),
    (lambda p: p['geojson']['features'][0]['geometry'].update(coordinates=[999, 22]), 422),
    (lambda p: p['geojson']['features'][0]['geometry'].update(type='GeometryCollection'), 422),
    (lambda p: p['request']['input'].update(field='unknown'), 422),
    (lambda p: p['geojson'].update(metadata='bad'), 422),
    (lambda p: p['geojson']['features'][0]['properties'].update(n=9007199254740992), 422),
])
def test_rejected_browser_publications_write_nothing(setup, mutation, status):
    repo, project, payload, client = setup
    mutation(payload)
    response = client.post(f'/v1/projects/{project.id}/browser-results', json=payload)
    assert response.status_code == status, response.text
    assert counts(repo) == (0, 0, 0, 0)
    assert repo.get_project(project.id).revision == project.revision


def test_browser_sources_cannot_cross_project_or_survive_removal(setup):
    repo, project, payload, client = setup
    foreign = repo.create_project(ProjectCreate(name='Other'))
    assert client.post(f'/v1/projects/{foreign.id}/browser-results', json=payload).status_code == 409
    repo.update_layer(project.id, project.layers[0].id, revision=project.revision, delete=True)
    assert client.post(f'/v1/projects/{project.id}/browser-results', json=payload).status_code == 409
    assert counts(repo) == (0, 0, 0, 0)


def test_browser_empty_result_is_legitimate_and_reusable(setup):
    repo, project, payload, client = setup
    payload['geojson']['features'] = []
    response = client.post(f'/v1/projects/{project.id}/browser-results', json=payload)
    assert response.status_code == 201
    layer = repo.get_project(project.id).layers[-1]
    assert repo.layer_content(project.id, layer.id)['descriptor']['feature_count'] == 0


def test_atomic_failure_rolls_back_all_publication_tables(setup, monkeypatch):
    repo, project, payload, client = setup
    def failure(*args):
        raise RuntimeError('injected failure after inserts')
    monkeypatch.setattr(repo, '_save_project', failure)
    with pytest.raises(RuntimeError):
        publish(repo, project.id, BrowserResult.model_validate(payload))
    assert counts(repo) == (0, 0, 0, 0)
    assert repo.get_project(project.id).revision == project.revision


def test_source_style_changes_do_not_invalidate_immutable_data_version(setup):
    repo, project, payload, client = setup
    repo.update_layer(project.id, project.layers[0].id, LayerUpdate(revision=project.revision, visible=False))
    assert client.post(f'/v1/projects/{project.id}/browser-results', json=payload).status_code == 201


def test_browser_task_is_accepted_but_service_worker_cannot_claim_it(setup):
    repo, project, payload, client = setup
    response = client.post(f'/v1/projects/{project.id}/tasks', json=payload['request'])
    assert response.status_code == 202
    assert response.json()["execution"]["location"] == "browser"
    assert repo.claim_task() is None
    assert counts(repo) == (1, 0, 0, 1)
