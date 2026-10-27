"""Runtime component states gate new work without invalidating admitted work."""
import base64
from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import workspace_api
from app.browser_results import BrowserResult, publish
from app.data import describe_collection
from app.main import app
from app.model_builder.compiler import compile_model
from app.model_builder.models import ModelGraph, ModelRunCreate, ModelSave
from app.model_builder.runtime import advance_models
from app.model_builder.store import ModelRepository
from app.registry import ToolError, get_registration
from app.schemas import WorkflowRequest
from app.store import Store
from app.task_worker import run as run_worker
from app.workflows import compile_workflow, execute_workflow
from app.workspace_models import LayerCreate, ProjectCreate, ResourceRef, TaskCreate
from app.workspace_store import WorkspaceStore
from generate_browser_raster_goldens import attach, request_for, source_blob, truth


FC = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'properties': {'n': 1},
    'geometry': {'type': 'Point', 'coordinates': [114.17, 22.32]}}]}


@pytest.fixture
def setup(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name='Runtime admission'))
    descriptor = describe_collection('Synthetic point', FC)
    isolated_store.save_dataset(descriptor, FC)
    project = repo.add_layer(project.id, LayerCreate(name=descriptor.name,
        resource=ResourceRef(kind='dataset', id=descriptor.id, version=descriptor.version)))
    monkeypatch.setattr(workspace_api, 'runner_for', lambda store: SimpleNamespace(repository=repo))
    with TestClient(app) as client:
        yield repo, project, client


def disable(client, *tool_ids):
    modules = sorted({get_registration(tool).spec.module_id for tool in tool_ids})
    response = client.post('/v1/system/extensions', json={'disabled': modules})
    assert response.status_code == 200, response.text
    return modules


def request_for_point(project, key='service', implementation=None):
    return TaskCreate(request_key=key, tool_id='vector.query', implementation_id=implementation,
        input={'source': {'kind': 'dataset', 'id': project.layers[0].resource.id}})


def browser_payload(project, key='direct-browser'):
    layer = project.layers[0]
    return {'request': request_for_point(project, key, 'browser-jsts').model_dump(mode='json'),
        'tool_version': '2.1.0', 'engine_version': '1.0.0',
        'sources': {'source': {'layer_id': layer.id, 'resource': layer.resource.model_dump(mode='json')}},
        'geojson': deepcopy(FC)}


def test_disabled_module_filters_all_catalogs_and_denies_new_work(setup):
    repo, project, client = setup
    modules = disable(client, 'vector.query')
    affected = {tool['id'] for tool in client.get('/v1/tools').json()['tools'] if tool['module_id'] in modules}
    assert not affected
    for url, key in [('/v1/model-tools', 'tools'), ('/v1/implementations', 'implementations')]:
        items = client.get(url).json()[key]
        assert all(item.get('tool_id', item.get('id')) != 'vector.query' for item in items)
    hits = client.post('/v1/tools/search', json={'query': 'vector.query'}).json()['tools']
    assert all(tool['module_id'] not in modules for tool in hits)
    request = request_for_point(project)
    assert client.post('/v1/runs', json=request.model_dump(include={'tool_id', 'input'})).status_code == 409
    assert client.post(f'/v1/projects/{project.id}/tasks', json=request.model_dump(mode='json')).status_code == 409
    assert repo.list_tasks(project.id) == [] and repo.store.list_runs() == []
    assert get_registration('vector.query') is not None
    # State survives opening another process-local repository against the same DB.
    from app.extensions import tool_enabled
    assert not tool_enabled('vector.query', Store(repo.store.path, recover_workflows=False))
    client.post('/v1/system/extensions', json={'disabled': []}).raise_for_status()
    assert client.post('/v1/runs', json=request.model_dump(include={'tool_id', 'input'})).status_code == 201


def test_existing_task_retry_and_queued_worker_survive_disable(setup):
    repo, project, client = setup
    request = request_for_point(project)
    task = repo.create_task(project.id, request)
    disable(client, 'vector.query')
    assert repo.create_task(project.id, request).id == task.id
    with pytest.raises(ToolError) as error:
        repo.create_task(project.id, request.model_copy(update={'request_key': 'new'}))
    assert error.value.status_code == 409
    claimed, token = repo.claim_task()
    assert claimed.id == task.id
    run_worker(str(repo.store.path), project.id, task.id, token)
    assert repo.get_task(project.id, task.id).status == 'succeeded'


def test_workflow_checks_all_nodes_before_writes_and_keeps_compiled_work(setup):
    repo, project, client = setup
    graph = WorkflowRequest.model_validate({'schema_version': '1.0.0', 'name': 'Admission graph', 'nodes': [
        {'id': 'query', 'tool_id': 'vector.query', 'input': request_for_point(project).input},
        {'id': 'buffer', 'tool_id': 'vector.buffer', 'input': {'source': {'node_id': 'query'}, 'distance': 10, 'unit': 'm'}}]})
    compiled = compile_workflow(graph, repo.store)
    disable(client, 'vector.buffer')
    response = client.post('/v1/workflows', json=graph.model_dump(mode='json'))
    assert response.status_code == 409, response.text
    assert repo.store.list_runs() == [] and repo.store.list_workflows() == []
    result = execute_workflow(graph, repo.store, compiled)
    assert result.status == 'succeeded'


def test_direct_browser_retry_returns_existing_but_new_publication_is_denied(setup):
    repo, project, client = setup
    payload = browser_payload(project)
    accepted = publish(repo, project.id, BrowserResult.model_validate(payload))
    disable(client, 'vector.query')
    assert publish(repo, project.id, BrowserResult.model_validate(payload)).id == accepted.id
    payload['request']['request_key'] = 'new-direct'
    response = client.post(f'/v1/projects/{project.id}/browser-results', json=payload)
    assert response.status_code == 409, response.text
    assert len(repo.list_tasks(project.id)) == 1


def test_leased_browser_task_claim_input_and_publication_survive_disable(setup):
    repo, project, client = setup
    task = repo.create_task(project.id, request_for_point(project, implementation='browser-jsts'))
    disable(client, 'vector.query')
    base = f'/v1/projects/{project.id}/tasks/{task.id}/browser'
    response = client.post(base + '/claim', json={})
    assert response.status_code == 200, response.text
    token = response.json()['lease_token']
    assert client.post(base + '/input', json={'lease_token': token}).status_code == 200
    output = {'lease_token': token, 'geojson': deepcopy(FC)}
    result = client.post(base + '/result', json=output)
    assert result.status_code == 200 and result.json()['status'] == 'succeeded', result.text
    assert client.post(base + '/result', json=output).json() == result.json()


def test_raster_new_snapshots_publications_denied_but_existing_receipt_survives(setup):
    repo, project, client = setup
    ref, binding = attach(repo, project.id, source_blob([[[8, 2]], [[2, 8]]]))
    payload = request_for(ref, binding)
    staged, _ = truth(repo.store, payload)
    output = {**payload, 'tiff_base64': base64.b64encode(staged.raster[1]).decode(),
        'metadata': staged.artifact['metadata']}
    base = f'/v1/projects/{project.id}'
    first = client.post(base + '/browser-raster-results', json=output)
    assert first.status_code == 201, first.text
    disable(client, 'raster.index')
    assert client.post(base + '/browser-raster-results', json=output).json() == first.json()
    assert client.post(base + '/browser-raster-input', json=payload).status_code == 409
    output = deepcopy(output)
    output['request']['request_key'] = 'new-raster'
    assert client.post(base + '/browser-raster-results', json=output).status_code == 409


def test_leased_raster_preparation_and_publication_survive_disable(setup):
    repo, project, client = setup
    ref, binding = attach(repo, project.id, source_blob([[[8, 2]], [[2, 8]]]))
    payload = request_for(ref, binding)
    staged, _ = truth(repo.store, payload)
    task = repo.create_task(project.id, TaskCreate.model_validate(payload['request']))
    disable(client, 'raster.index')
    base = f'/v1/projects/{project.id}/tasks/{task.id}/browser'
    claimed = client.post(base + '/claim', json={})
    assert claimed.status_code == 200, claimed.text
    token = claimed.json()['lease_token']
    prepared = client.post(base + '/input', json={'lease_token': token})
    assert prepared.status_code == 200, prepared.text
    result = client.post(base + '/result', json={'lease_token': token,
        'tiff_base64': base64.b64encode(staged.raster[1]).decode(), 'metadata': staged.artifact['metadata']})
    assert result.status_code == 200 and result.json()['status'] == 'succeeded', result.text


def test_accepted_model_can_schedule_later_tasks_after_disable(setup):
    repo, project, client = setup
    models = ModelRepository(repo)
    graph = ModelGraph.model_validate({'version': 1, 'name': 'Accepted model', 'nodes': [
        {'id': 'in', 'kind': 'input', 'layer_id': project.layers[0].id},
        {'id': 'query', 'kind': 'tool', 'tool_id': 'vector.query', 'parameters': {}},
        {'id': 'out', 'kind': 'output'}], 'edges': [
        {'id': 'e1', 'source': 'in', 'target': 'query', 'target_port': 'source'},
        {'id': 'e2', 'source': 'query', 'target': 'out', 'target_port': 'source'}]})
    model = models.save_model(project.id, ModelSave(graph=graph))
    request = ModelRunCreate(model_id=model.id, revision=model.revision, request_key='accepted-model')
    run = models.create_run(project.id, request)
    disable(client, 'vector.query')
    assert models.create_run(project.id, request).id == run.id
    with pytest.raises(ToolError):
        compile_model(repo, project.id, graph)
    with pytest.raises(ToolError):
        models.create_run(project.id, request.model_copy(update={'request_key': 'new-model'}))
    for _ in range(8):
        advance_models(models)
        claimed = repo.claim_task()
        if claimed:
            task, token = claimed
            run_worker(str(repo.store.path), project.id, task.id, token)
    assert models.get_run(project.id, run.id).status == 'succeeded'


def test_disabled_qgis_blocks_catalog_and_optional_buffer_implementation(setup, monkeypatch):
    repo, project, client = setup
    monkeypatch.setattr('app.providers.qgis.catalog', lambda: pytest.fail('disabled provider must not run'))
    monkeypatch.setattr('app.providers.qgis.algorithm_help', lambda _: pytest.fail('disabled provider must not run'))
    disable(client, 'qgis.run')
    assert client.get('/v1/providers/qgis/algorithms').status_code == 409
    assert client.get('/v1/providers/qgis/algorithms/native:buffer').status_code == 409
    implementations = client.get('/v1/implementations').json()['implementations']
    assert not any(item['id'] == 'qgis' for item in implementations)
    assert any(item['tool_id'] == 'vector.buffer' and item['id'] == 'python' for item in implementations)
    request = TaskCreate(request_key='qgis-buffer', tool_id='vector.buffer', implementation_id='qgis',
        input={**request_for_point(project).input, 'distance': 10, 'unit': 'm'})
    with pytest.raises(ToolError) as error:
        repo.create_task(project.id, request)
    assert error.value.status_code == 409
