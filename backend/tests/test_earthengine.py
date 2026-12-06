"""Synthetic provider tests; live OAuth/cloud acceptance is recorded separately."""
from copy import deepcopy
from types import SimpleNamespace
import numpy as np
import pytest
from fastapi.testclient import TestClient
from rasterio.transform import Affine
from app.main import app
from app import workspace_api
from app.earthengine import engine,storage
from app.earthengine.models import Search,Ndvi,COLLECTION
from app.registry import ToolError,dispatch
from app.workspace_store import WorkspaceStore,TaskOutputStore
from app.workspace_models import ProjectCreate,TaskCreate,LayerCreate,ResourceRef
from app.model_builder.models import ModelGraph,ModelSave,ModelRunCreate
from app.model_builder.compiler import compile_model,GraphError
from app.model_builder.store import ModelRepository
from app.model_builder.runtime import advance_models
from app.extensions import synchronize

@pytest.fixture
def setup(isolated_store,monkeypatch):
    repo=WorkspaceStore(isolated_store);p=repo.create_project(ProjectCreate(name='Synthetic cloud project'))
    q=Search(collection_id=COLLECTION,bbox=[24.92576,60.19558,24.93274,60.19929],start='2024-06-01',end='2024-06-08')
    raw={'scene_id':COLLECTION+'/synthetic-scene','collection_id':COLLECTION,'query':q.model_dump(mode='json'),'projection':{'crs':'EPSG:32635','transform':[10,0,300000,0,-10,6800000]}}
    scene=storage.save(repo,p.id,[raw])[0]
    monkeypatch.setattr(engine,'configuration',lambda:{'sdk_available':True,'project_configured':True,'execution_verified':False})
    monkeypatch.setattr(workspace_api,'runner_for',lambda store:SimpleNamespace(repository=repo))
    return repo,p,scene

def graph(scene):
    return ModelGraph.model_validate({'name':'Synthetic cloud statistics','nodes':[{'id':'cloud','kind':'tool','tool_id':'earthengine.ndvi','parameters':{'scene':scene['reference']}},{'id':'stats','kind':'tool','tool_id':'raster.stats','parameters':{}},{'id':'out','kind':'output','label':'Cloud statistics'}],'edges':[{'id':'e1','source':'cloud','target':'stats','target_port':'source'},{'id':'e2','source':'stats','target':'out','target_port':'source'}]})

def test_cloud_scene_is_not_a_raster_and_foreign_or_stale_refs_rejected(setup):
    repo,p,scene=setup;other=repo.create_project(ProjectCreate(name='Other'))
    assert repo.project_context(p.id)['earthengine_scenes'][0]['id']==scene['id']
    with pytest.raises(ToolError,match='云场景'):repo.add_layer(p.id,LayerCreate(name='Not pixels',resource=ResourceRef.model_validate(scene['reference'])))
    request=TaskCreate(request_key='source-check',tool_id='earthengine.ndvi',input={'scene':scene['reference']})
    with pytest.raises(ToolError,match='belong'):repo.create_task(other.id,request)
    changed=deepcopy(scene['reference']);changed['version']='stale'
    with pytest.raises(ToolError,match='版本'):repo.create_task(p.id,request.model_copy(update={'input':{'scene':changed}}))
    with pytest.raises(GraphError,match='不属于'):compile_model(repo,other.id,graph(scene))
    assert not repo.list_tasks(p.id) and not repo.list_tasks(other.id)

def test_cloud_model_no_network_at_compile_then_atomically_publish_only_final(setup,monkeypatch):
    repo,p,scene=setup
    def compute(record):
        values=np.array([[.2,.4],[.6,0]],dtype='float32');mask=np.array([[True,True],[True,False]])
        return values,mask,Affine(10,0,385000,0,-10,6675000),'EPSG:32635',{'cloud_computed':True,'scene_id':record['scene_id']}
    monkeypatch.setattr(engine,'compute',compute)
    modelgraph=graph(scene);compiled=compile_model(repo,p.id,modelgraph)
    assert compiled['resolved_inputs']['fixed:cloud:scene:'+scene['id']]['version']==scene['version']
    models=ModelRepository(repo);m=models.save_model(p.id,ModelSave(graph=modelgraph));run=models.create_run(p.id,ModelRunCreate(model_id=m.id,revision=1,request_key='model-cloud'))
    for _ in range(15):
        advance_models(models)
        claimed=repo.claim_task()
        if claimed:
            task,token=claimed
            dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,p.id,task.id,token),task.request.context,persist_failure=True)
        run=models.get_run(p.id,run.id)
        if run.status=='succeeded':break
    assert run.status=='succeeded' and len(run.outputs)==1
    assert len(repo.get_project(p.id).layers)==1
    assert all(not t.publish_layer for t in repo.list_tasks(p.id))
    artifact=repo.store.get_artifact(run.outputs[0]['artifact_id'])[0]
    assert artifact['metadata']['valid_count']==3
    assert artifact['metadata']['mean']==pytest.approx(.4)
    assert storage.list_scenes(WorkspaceStore(repo.store),p.id)[0]['reference']==scene['reference']

def test_empty_search_and_extension_disabled_do_not_create_layers(setup,monkeypatch):
    repo,p,scene=setup;monkeypatch.setattr(engine,'search',lambda query:[])
    with TestClient(app) as client:
        response=client.post('/v1/projects/'+p.id+'/gee/search',json={'collection_id':COLLECTION,'bbox':[24,60,25,61],'start':'2024-01-01','end':'2024-02-01'})
        assert response.status_code==200 and response.json()['empty'] is True
        assert not repo.get_project(p.id).layers
        synchronize(repo.store,['earthengine.cloud'])
        assert client.get('/v1/earthengine/catalog').status_code==409
        assert client.post('/v1/projects/'+p.id+'/gee/search',json={}).status_code==409
    with pytest.raises(ToolError,match='关闭'):repo.create_task(p.id,TaskCreate(request_key='disabled',tool_id='earthengine.ndvi',input={'scene':scene['reference']}))

@pytest.mark.parametrize('change',[{'bbox':[True,0,1,1]},{'bbox':[0,0,float('nan'),1]},{'bbox':[170,0,-170,1]},{'end':'2023-01-01'},{'collection_id':'unregistered/collection'},{'limit':11}])
def test_query_rejects_unregistered_or_invalid_requests(change):
    with pytest.raises(ValueError):Search.model_validate({'collection_id':COLLECTION,'bbox':[24,60,25,61],'start':'2024-01-01','end':'2024-02-01',**change})

def test_budget_refuses_before_cloud_or_download(monkeypatch):
    monkeypatch.setattr(engine,'sdk',lambda:pytest.fail('must not contact cloud'))
    with pytest.raises(ToolError,match='预算'):engine.compute({'projection':{'crs':'EPSG:32635','transform':[10,0,300000,0,-10,6800000]},'query':{'bbox':[24,60,25,61]}})

def test_vendor_failures_never_return_signed_urls():
    def fail():raise RuntimeError('https://example.googleapis.com/?token=SECRET')
    with pytest.raises(ToolError) as error:engine.cloud_call(fail)
    assert 'SECRET' not in str(error.value) and 'https' not in str(error.value)

def test_cancelled_cloud_task_cannot_publish_late_result(setup,monkeypatch):
    repo,p,scene=setup
    task=repo.create_task(p.id,TaskCreate(request_key='cancel-before-publication',tool_id='earthengine.ndvi',input={'scene':scene['reference']}))
    task,token=repo.claim_task();repo.cancel_task(p.id,task.id)
    monkeypatch.setattr(engine,'compute',lambda record:(np.ones((2,2),dtype='float32'),np.ones((2,2),dtype=bool),Affine(10,0,385000,0,-10,6675000),'EPSG:32635',{'cloud_computed':True}))
    with pytest.raises(ToolError,match='cancelled'):dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,p.id,task.id,token),task.request.context)
    assert not repo.get_project(p.id).layers and not repo.store.list_runs()

def test_missing_sdk_or_project_keeps_core_catalog_available(monkeypatch):
    monkeypatch.delenv('GEOSPACE_GEE_PROJECT',raising=False)
    with pytest.raises(ToolError,match='GEOSPACE_GEE_PROJECT'):engine.sdk()
    from app.registry import list_tools
    assert 'vector.buffer' in {t.id for t in list_tools()}


def test_composite_grid_alignment_and_budget_refusal(monkeypatch):
    from app.earthengine.models import Composite
    monkeypatch.setattr(engine, 'sdk', lambda: pytest.fail('must not contact cloud on budget failure'))
    transform, width, height, crs_str = engine.composite_grid([116.0, 29.0, 116.1, 29.1], 'EPSG:32650', 200.0, 6)
    assert crs_str == 'EPSG:32650' and transform[0] == 200.0 and transform[4] == -200.0
    assert width > 0 and height > 0
    oversized = Composite(bbox=[115.0, 28.0, 118.0, 31.0], start='2024-07-01', end='2024-09-01', scale_m=10.0, band_preset='all_6band')
    with pytest.raises(ToolError, match='预算'):
        engine.compute_composite(oversized)


def test_composite_model_zero_input_node_runs_mndwi_pipeline(setup, monkeypatch):
    repo, p, _ = setup
    def fake_composite(data):
        values = np.stack([
            np.full((4, 4), 0.10, dtype='float64'),  # B3 Green
            np.full((4, 4), 0.12, dtype='float64'),  # B4 Red
            np.full((4, 4), 0.25, dtype='float64'),  # B8 NIR
            np.array([[0.02, 0.02, 0.30, 0.30], [0.02, 0.02, 0.30, 0.30], [0.02, 0.02, 0.30, 0.30], [0.02, 0.02, 0.30, 0.30]], dtype='float64'),  # B11 SWIR1
        ])
        mask = np.ones((4, 4, 4), dtype=bool)
        mask[:, 3, 3] = False
        return values, mask, Affine(200, 0, 400000, 0, -200, 3250000), 'EPSG:32650', ['Green (B3)', 'Red (B4)', 'NIR (B8)', 'SWIR1 (B11)'], {'cloud_computed': True, 'image_count': 4, 'valid_fraction': 15 / 16}
    monkeypatch.setattr(engine, 'compute_composite', fake_composite)
    comp_graph = ModelGraph.model_validate({
        'name': 'Synthetic GEE composite water extraction',
        'nodes': [
            {'id': 'gee', 'kind': 'tool', 'tool_id': 'earthengine.s2_composite', 'implementation_id': 'earthengine',
             'parameters': {'bbox': [116.16, 28.90, 116.24, 28.98], 'start': '2024-07-01', 'end': '2024-09-01', 'band_preset': 'water_4band', 'target_crs': 'EPSG:32650', 'scale_m': 200}},
            {'id': 'mndwi', 'kind': 'tool', 'tool_id': 'raster.index', 'parameters': {'index': 'MNDWI', 'band_a': 1, 'band_b': 4}},
            {'id': 'otsu', 'kind': 'tool', 'tool_id': 'raster.otsu', 'parameters': {'band': 1, 'bins': 32}},
            {'id': 'out', 'kind': 'output', 'label': '合成水体掩膜'},
        ],
        'edges': [
            {'id': 'e1', 'source': 'gee', 'target': 'mndwi', 'target_port': 'source'},
            {'id': 'e2', 'source': 'mndwi', 'target': 'otsu', 'target_port': 'source'},
            {'id': 'e3', 'source': 'otsu', 'target': 'out', 'target_port': 'source'},
        ],
    })
    compile_model(repo, p.id, comp_graph)
    models = ModelRepository(repo)
    m = models.save_model(p.id, ModelSave(graph=comp_graph))
    run = models.create_run(p.id, ModelRunCreate(model_id=m.id, revision=1, request_key='model-composite'))
    for _ in range(20):
        advance_models(models)
        claimed = repo.claim_task()
        if claimed:
            task, token = claimed
            dispatch(task.request.tool_id, task.request.input, TaskOutputStore(repo, p.id, task.id, token), task.request.context, persist_failure=True)
        run = models.get_run(p.id, run.id)
        if run.status in ('succeeded', 'failed'):
            break
    assert run.status == 'succeeded', run
    artifact = repo.store.get_artifact(run.outputs[0]['artifact_id'])[0]
    assert artifact['metadata']['selected_count'] == 8
    assert artifact['metadata']['valid_count'] == 15
    assert artifact['metadata']['area_km2'] == pytest.approx(8 * 0.04)
