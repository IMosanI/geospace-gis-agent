from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.data import describe_collection
from app.main import app
from app.store import Store
from app.workspace_models import LayerCreate, LayerStyle, ProjectCreate, ResourceRef, TaskCreate
from app.workspace_store import WorkspaceStore, TaskOutputStore
from app.registry import dispatch


@pytest.fixture
def setup(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name='Distinct layer styles'))
    geojson = {'type':'FeatureCollection','features':[{'type':'Feature','properties':{},'geometry':{'type':'Point','coordinates':[114.17,22.3]}}]}
    dataset = describe_collection('Source', geojson)
    isolated_store.save_dataset(dataset, geojson)
    ref = ResourceRef(kind='dataset', id=dataset.id, version=dataset.version)
    return repo, project, ref


def test_import_colors_are_distinct_persistent_and_safe_for_concurrent_imports(setup):
    repo, project, ref = setup
    def add(index):
        repo.add_layer(project.id, LayerCreate(name=f'Layer {index}', resource=ref))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(add, range(16)))
    saved = repo.get_project(project.id)
    assert len({layer.style.color for layer in saved.layers}) == 16
    assert len({layer.style.outline for layer in saved.layers}) == 16
    assert all(layer.style.opacity == 1 for layer in saved.layers)
    assert WorkspaceStore(Store(repo.store.path)).get_project(project.id).layers == saved.layers


def test_explicit_styles_and_existing_layers_are_preserved(setup):
    repo, project, ref = setup
    explicit = LayerStyle(color='#4477AA', outline='#112233', point_color='#ABCDEF', opacity=.65)
    saved = repo.add_layer(project.id, LayerCreate(name='Custom',resource=ref,style=explicit))
    saved = repo.add_layer(project.id, LayerCreate(name='Auto',resource=ref))
    assert saved.layers[0].style == explicit
    assert saved.layers[1].style.color.lower() not in {'#4477aa','#112233','#abcdef'}
    other = repo.create_project(ProjectCreate(name='Other'))
    fresh = repo.add_layer(other.id, LayerCreate(name='Fresh',resource=ref))
    assert fresh.layers[0].style.color == '#4477aa'


@pytest.mark.parametrize('opacity', [0, 1])
def test_opacity_endpoints_round_trip_through_http_and_store(setup, opacity):
    repo, project, ref = setup
    saved = repo.add_layer(project.id, LayerCreate(name='Layer',resource=ref))
    with TestClient(app) as client:
        response = client.patch(f'/v1/projects/{project.id}/layers/{saved.layers[0].id}', json={
            'revision':saved.revision, 'style':{**saved.layers[0].style.model_dump(mode='json'),'opacity':opacity}})
        assert response.status_code == 200, response.text
        assert response.json()['layers'][0]['style']['opacity'] == opacity
        assert client.get(f'/v1/projects/{project.id}').json()['layers'][0]['style']['opacity'] == opacity
    assert WorkspaceStore(Store(repo.store.path)).get_project(project.id).layers[0].style.opacity == opacity


def test_service_output_color_differs_from_imported_input(setup):
    repo, project, ref = setup
    repo.add_layer(project.id,LayerCreate(name='Input',resource=ref))
    repo.create_task(project.id,TaskCreate(request_key='buffer',tool_id='vector.buffer',input={'source':{'kind':ref.kind,'id':ref.id},'distance':100,'unit':'m'}))
    task, token = repo.claim_task()
    dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,project.id,task.id,token),task.request.context)
    layers = repo.get_project(project.id).layers
    assert len(layers) == 2 and layers[0].style.color != layers[1].style.color
    assert all(layer.style.opacity == 1 for layer in layers)
