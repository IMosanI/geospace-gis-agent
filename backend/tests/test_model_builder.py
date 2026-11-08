"""Model DAG execution uses real GIS results, persistent tasks and atomic outputs."""
import copy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import time
import pytest
from fastapi.testclient import TestClient
from app import workspace_api
from app.main import app
from app.registry import ToolError, dispatch
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef
from app.workspace_store import WorkspaceStore, TaskOutputStore
from app.model_builder.models import ModelGraph, ModelSave, ModelRunCreate
from app.model_builder.compiler import compile_model, GraphError, model_catalog
from app.model_builder.store import ModelRepository
from app.model_builder.runtime import advance_models
from app.data import describe_collection
from app.store import Store

@pytest.fixture
def setup(isolated_store):
    repo=WorkspaceStore(isolated_store);models=ModelRepository(repo)
    p=repo.create_project(ProjectCreate(name='Synthetic model project'))
    geo={'type':'FeatureCollection','features':[{'type':'Feature','properties':{'name':'A'},'geometry':{'type':'Point','coordinates':[114.17,22.32]}}]}
    d=describe_collection('Synthetic source',geo);repo.store.save_dataset(d,geo)
    p=repo.add_layer(p.id,LayerCreate(name='source',resource=ResourceRef(kind='dataset',id=d.id,version=d.version)))
    graph=ModelGraph.model_validate({'version':1,'name':'Buffer chain','nodes':[
      {'id':'in','kind':'input','layer_id':p.layers[0].id},
      {'id':'buffer','kind':'tool','tool_id':'vector.buffer','parameters':{'distance':100,'unit':'m'}},
      {'id':'query','kind':'tool','tool_id':'vector.query','parameters':{}},
      {'id':'out','kind':'output','label':'Final buffer'}],
      'edges':[{'id':'e1','source':'in','target':'buffer','target_port':'source'},
               {'id':'e2','source':'buffer','target':'query','target_port':'source'},
               {'id':'e3','source':'query','target':'out','target_port':'source'}]})
    return repo,models,p,graph

def start(setup,key='run-1'):
    repo,models,p,graph=setup
    model=models.save_model(p.id,ModelSave(graph=graph))
    req=ModelRunCreate(model_id=model.id,revision=model.revision,request_key=key)
    return model,models.create_run(p.id,req),req

def drain(repo,models,run,limit=30):
    for _ in range(limit):
        advance_models(models)
        claimed=repo.claim_task()
        if claimed:
            task,token=claimed
            dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,task.project_id,task.id,token),task.request.context,persist_failure=True,implementation_id=task.request.implementation_id)
        current=models.get_run(run.project_id,run.id)
        if current.status not in ('queued','running','cancelling'):return current
    raise AssertionError('run did not finish')

def test_real_chain_persists_only_named_output_and_survives_reload(setup):
    repo,models,p,graph=setup;model,run,req=start(setup)
    advance_models(models) # input
    advance_models(models) # buffer queued
    # Simulate coordinator restart before computation; task pointer is durable.
    reloaded=WorkspaceStore(Store(repo.store.path,recover_workflows=False));models2=ModelRepository(reloaded)
    result=drain(reloaded,models2,run)
    assert result.status=='succeeded' and len(result.outputs)==1
    assert [step.status for step in result.steps]==['succeeded']*4
    assert len(reloaded.get_project(p.id).layers)==2
    assert reloaded.get_project(p.id).layers[0].name=='Final buffer'
    tasks=reloaded.list_tasks(p.id)
    assert len(tasks)==2 and all(t.model_run_id==run.id and not t.publish_layer and not t.output_layer_id for t in tasks)
    assert reloaded.store.get_artifact(result.outputs[0]['artifact_id'])[0]['features'][0]['geometry']['type']=='Polygon'
    for _ in range(3):advance_models(models2)
    assert len(reloaded.get_project(p.id).layers)==2
    assert models2.create_run(p.id,req).id==run.id

@pytest.mark.parametrize('change,fragment',[
    ('cycle','循环'),('missing','不存在'),('duplicate','多条'),('wrongtype','类型'),('unknownparam','参数'),('missinglayer','有效输入'),('unknownport','未知数据端口'),('foreign','不属于')])
def test_invalid_graph_never_creates_tasks(setup,change,fragment):
    repo,models,p,graph=setup;raw=graph.model_dump(mode='json')
    if change=='cycle':raw['edges'][0]['source']='query'
    if change=='missing':raw['edges'][0]['source']='gone'
    if change=='duplicate':raw['edges'].append({**raw['edges'][0],'id':'duplicate'})
    if change=='wrongtype':raw['nodes'][1]['tool_id']='raster.describe';raw['nodes'][1]['parameters']={}
    if change=='unknownparam':raw['nodes'][1]['parameters']['invented']=True
    if change=='missinglayer':raw['nodes'][0]['layer_id']='gone'
    if change=='unknownport':raw['edges'][0]['target_port']='invented'
    if change=='foreign':
        raw['edges']=raw['edges'][1:];raw['nodes'][1]['parameters']['source']={'kind':'dataset','id':'foreign'}
    invalid=ModelGraph.model_validate(raw)
    model=models.save_model(p.id,ModelSave(graph=invalid))
    with pytest.raises(GraphError,match=fragment):models.create_run(p.id,ModelRunCreate(model_id=model.id,revision=1,request_key='bad'))
    assert repo.list_tasks(p.id)==[] and models.list_runs(p.id)==[]

def test_revision_conflict_isolation_and_idempotency(setup):
    repo,models,p,graph=setup;model,run,req=start(setup)
    other=repo.create_project(ProjectCreate(name='Other project'))
    with pytest.raises(ToolError,match='not found'):models.get_model(other.id,model.id)
    with pytest.raises(ToolError,match='not found'):models.get_run(other.id,run.id)
    updated=models.save_model(p.id,ModelSave(graph=graph,revision=1),model.id)
    with pytest.raises(ToolError,match='修改'):models.save_model(p.id,ModelSave(graph=graph,revision=1),model.id)
    with pytest.raises(ToolError,match='变化'):models.create_run(p.id,req.model_copy(update={'request_key':'new'}))
    assert models.create_run(p.id,req).id==run.id
    with pytest.raises(ToolError,match='different input'):models.create_run(p.id,req.model_copy(update={'revision':2}))
    assert updated.revision==2

def test_concurrent_coordinators_and_retry_do_not_duplicate(setup):
    repo,models,p,graph=setup;model,run,req=start(setup)
    with ThreadPoolExecutor(4) as pool:ids=list(pool.map(lambda _:models.create_run(p.id,req).id,range(4)))
    assert len(set(ids))==1
    for _ in range(2):
        with ThreadPoolExecutor(4) as pool:list(pool.map(lambda _:advance_models(models),range(4)))
    assert len(repo.list_tasks(p.id))==1
    assert drain(repo,models,run).status=='succeeded'
    assert len(repo.get_project(p.id).layers)==2

def test_cancel_queued_and_running_never_starts_next_node(setup):
    repo,models,p,graph=setup;model,run,req=start(setup)
    advance_models(models);advance_models(models)
    task,token=repo.claim_task()
    models.cancel_run(p.id,run.id);advance_models(models)
    assert models.get_run(p.id,run.id).status=='cancelling'
    assert not repo.heartbeat(task.id,token)
    repo.settle(p.id,task.id,token,'cancelled');advance_models(models)
    assert models.get_run(p.id,run.id).status=='cancelled'
    assert len(repo.list_tasks(p.id))==1 and len(repo.get_project(p.id).layers)==1

def test_failure_skips_dependents_and_has_no_output(setup):
    repo,models,p,graph=setup;model,run,req=start(setup)
    advance_models(models);advance_models(models);task,token=repo.claim_task()
    repo.settle(p.id,task.id,token,'failed','Synthetic GIS failure');advance_models(models)
    result=models.get_run(p.id,run.id)
    assert result.status=='failed' and 'Synthetic GIS failure' in result.error
    assert [s.status for s in result.steps]==['succeeded','failed','skipped','skipped']
    assert result.outputs==[] and len(repo.list_tasks(p.id))==1

def test_document_output_and_versioned_fixed_resource(setup):
    repo,models,p,graph=setup
    raw=graph.model_dump(mode='json');raw['nodes']=raw['nodes'][:2]+raw['nodes'][-1:]
    raw['nodes'][1].update(tool_id='data.describe',parameters={'source':p.layers[0].resource.model_dump(mode='json')})
    raw['edges']=[{'id':'final','source':'buffer','target':'out','target_port':'source'}]
    graph=ModelGraph.model_validate(raw);model=models.save_model(p.id,ModelSave(graph=graph))
    run=models.create_run(p.id,ModelRunCreate(model_id=model.id,revision=1,request_key='doc'))
    result=drain(repo,models,run)
    assert result.status=='succeeded' and result.outputs[0]['kind']=='document'
    assert len(repo.get_project(p.id).layers)==1
    raw['nodes'][1]['parameters']['source']['version']='invalid'
    with pytest.raises(GraphError,match='版本'):compile_model(repo,p.id,ModelGraph.model_validate(raw))

def test_http_catalog_bounds_saved_draft_and_validation(setup,monkeypatch):
    repo,models,p,graph=setup
    monkeypatch.setattr(workspace_api,'runner_for',lambda store:SimpleNamespace(repository=repo))
    with TestClient(app) as client:
        catalog=client.get('/v1/model-tools').json()
        assert len(catalog['tools'])==62
        assert {'vector.buffer','vector.union','raster.calculator','raster.zonal'} <= {t['id'] for t in catalog['tools']}
        root='/v1/projects/'+p.id
        assert client.post(root+'/models/validate',json=graph.model_dump(mode='json')).json()['valid']
        response=client.post(root+'/models',json={'graph':graph.model_dump(mode='json')})
        assert response.status_code==201
        model=response.json()
        assert client.post(root+'/model-runs',json={'model_id':model['id'],'revision':1,'request_key':'http'}).status_code==202
        assert client.post(root+'/models/validate',content=b' '* (256*1024+1)).status_code==413
        raw=graph.model_dump(mode='json');raw['nodes'][1]['parameters']['distance']=-1
        checked=client.post(root+'/models/validate',json=raw).json()
        assert not checked['valid'] and checked['issues'][0]['node_id']=='buffer'
        assert client.delete(root+'/models/'+model['id']+'?revision=1').status_code==200

def test_hidden_parameter_dependency_and_malformed_list_rejected(setup):
    repo,models,p,graph=setup;raw=graph.model_dump(mode='json')
    raw['edges']=raw['edges'][1:]
    raw['nodes'][1]['parameters']['source']={'node_id':'query'}
    with pytest.raises(GraphError,match='画板连线'):compile_model(repo,p.id,ModelGraph.model_validate(raw))
    raw=graph.model_dump(mode='json');raw['nodes'][1].update(tool_id='map.thematic',parameters={'overlays':5});raw['edges']=raw['edges'][:1]+raw['edges'][-1:];raw['edges'][-1]['source']='buffer';raw['nodes'].pop(2)
    with pytest.raises(GraphError,match='参数'):compile_model(repo,p.id,ModelGraph.model_validate(raw))

def test_real_worker_model_execution_and_recovery(setup):
    from app.task_runtime import TaskRunner
    repo,models,p,graph=setup;model,run,req=start(setup)
    runner=TaskRunner(repo).start()
    try:
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            state=models.get_run(p.id,run.id)
            if state.status not in ('queued','running','cancelling'):break
            time.sleep(.05)
        assert state.status=='succeeded',state.model_dump()
        assert len(repo.get_project(p.id).layers)==2
    finally:runner.stop()

def test_output_and_run_pointer_rollback_together(setup,monkeypatch):
    repo,models,p,graph=setup;model,run,req=start(setup)
    # Complete inputs and tools, leaving the output node pending.
    for _ in range(3):
        advance_models(models)
        if claimed:=repo.claim_task():
            task,token=claimed;dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,p.id,task.id,token),task.request.context,persist_failure=True)
    saved=models.save_run_in
    def broken(c,r):
        if r.outputs:raise RuntimeError('Synthetic lost transaction')
        return saved(c,r)
    monkeypatch.setattr(models,'save_run_in',broken)
    with pytest.raises(RuntimeError,match='lost transaction'):advance_models(models)
    assert len(repo.get_project(p.id).layers)==1
    assert models.get_run(p.id,run.id).outputs==[]
    monkeypatch.setattr(models,'save_run_in',saved)
    assert drain(repo,models,run).status=='succeeded'
    assert len(repo.get_project(p.id).layers)==2

def test_two_inputs_buffer_and_clip_only_publish_final_geometry(setup):
    from shapely.geometry import shape
    repo,models,p,graph=setup
    geo={'type':'FeatureCollection','features':[{'type':'Feature','properties':{},'geometry':{'type':'Polygon','coordinates':[[[114.1695,22.3195],[114.1705,22.3195],[114.1705,22.3205],[114.1695,22.3205],[114.1695,22.3195]]]}}]}
    desc=describe_collection('Synthetic clipping area',geo);repo.store.save_dataset(desc,geo)
    p=repo.add_layer(p.id,LayerCreate(name='area',resource=ResourceRef(kind='dataset',id=desc.id,version=desc.version)))
    raw=graph.model_dump(mode='json');raw['nodes'].insert(1,{'id':'area','kind':'input','layer_id':p.layers[-1].id})
    node=next(n for n in raw['nodes'] if n['id']=='query');node.update(tool_id='vector.intersection',parameters={})
    edge=next(e for e in raw['edges'] if e['target']=='query');edge['target_port']='left'
    raw['edges'].append({'id':'mask','source':'area','target':'query','target_port':'right'})
    graph=ModelGraph.model_validate(raw);model=models.save_model(p.id,ModelSave(graph=graph))
    run=models.create_run(p.id,ModelRunCreate(model_id=model.id,revision=1,request_key='buffer-clip'))
    result=drain(repo,models,run);assert result.status=='succeeded',result.error
    artifact=repo.store.get_artifact(result.outputs[0]['artifact_id'])[0]
    assert len(artifact['features'])==1
    assert shape(geo['features'][0]['geometry']).buffer(1e-8).covers(shape(artifact['features'][0]['geometry']))
    assert len(repo.get_project(p.id).layers)==3 and len(repo.list_tasks(p.id))==2

def test_fixed_resource_snapshot_keys_cannot_shadow_input_node_ids(setup):
    repo,models,p,graph=setup
    body=repo.store.get_dataset(p.layers[0].resource.id)[1]
    desc=describe_collection('Second synthetic source',body);repo.store.save_dataset(desc,body)
    p=repo.add_layer(p.id,LayerCreate(name='second',resource=ResourceRef(kind='dataset',id=desc.id,version=desc.version)))
    shadow='t-source-'+p.layers[0].resource.id
    graph=ModelGraph.model_validate({'version':1,'name':'Snapshot namespace','nodes':[
       {'id':shadow,'kind':'input','layer_id':p.layers[-1].id},
       {'id':'t','kind':'tool','tool_id':'data.describe','parameters':{'source':p.layers[0].resource.model_dump(mode='json')}},
       {'id':'out','kind':'output'}],
       'edges':[{'id':'e','source':shadow,'target':'out','target_port':'source'}]})
    compiled=compile_model(repo,p.id,graph)
    assert compiled['resolved_inputs'][shadow]['id']==desc.id
    model=models.save_model(p.id,ModelSave(graph=graph))
    run=models.create_run(p.id,ModelRunCreate(model_id=model.id,revision=1,request_key='namespace'))
    result=drain(repo,models,run)
    assert result.status=='succeeded'
    assert repo.get_project(p.id).layers[-1].resource.id==desc.id


def test_qgis_model_uses_selected_engine_for_layers_and_intermediate_artifacts(setup, monkeypatch):
    from pathlib import Path
    from app.providers import qgis
    from app.registry import get_registration
    repo, models, p, graph = setup
    monkeypatch.setattr(qgis, 'executable', lambda: Path('/synthetic/qgis_process'))
    calls = []
    builtin = get_registration('vector.buffer').handler

    def controlled_qgis(data, store):
        calls.append(data.source.kind)
        return builtin(data, store)

    monkeypatch.setattr(qgis, 'metric_buffer', controlled_qgis)
    graph.nodes[1].implementation_id = 'qgis'
    graph.nodes[2].tool_id = 'vector.buffer'
    graph.nodes[2].implementation_id = 'qgis'
    graph.nodes[2].parameters = {'distance': 10, 'unit': 'm'}
    _, run, _ = start(setup)
    # Compilation selects/validates, but must not execute the handler.
    assert calls == []
    result = drain(repo, models, run)
    assert result.status == 'succeeded', result.error
    assert calls == ['dataset', 'artifact']
    for task in repo.list_tasks(p.id):
        assert task.request.implementation_id == 'qgis'
        assert repo.store.get_run(task.run_id).implementation_id == 'qgis'
        assert repo.store.get_artifact(task.artifact_id)[0]['metadata']['implementation_id'] == 'qgis'
    assert len(repo.get_project(p.id).layers) == 2


@pytest.mark.parametrize('implementation,tool_id,configured,coordinate,disabled', [
    ('qgis', 'vector.buffer', False, False, False),
    ('qgis', 'vector.buffer', True, True, False),
    ('qgis', 'vector.query', True, False, False),
    ('arcpy', 'vector.query', True, False, False),
    ('unknown', 'vector.buffer', True, False, False),
    ('qgis', 'vector.buffer', True, False, True),
])
def test_model_and_task_reject_same_invalid_engine_selection(setup, monkeypatch, implementation, tool_id, configured, coordinate, disabled):
    from pathlib import Path
    from app.providers import qgis
    from app.extensions import synchronize
    from app.workspace_models import TaskCreate
    repo, models, p, graph = setup
    monkeypatch.setattr(qgis, 'executable', lambda: Path('/synthetic/qgis_process') if configured else None)
    if disabled:
        synchronize(repo.store, ['qgis.processing'])
    node = graph.nodes[1]
    node.tool_id, node.implementation_id = tool_id, implementation
    node.parameters = {'distance': 100, 'unit': 'm'} if tool_id == 'vector.buffer' else {}
    if coordinate:
        graph.edges = graph.edges[1:]
        node.parameters['coordinate'] = [114.17, 22.32]
    raw = dict(node.parameters)
    if not coordinate:
        raw['source'] = {'kind': p.layers[0].resource.kind, 'id': p.layers[0].resource.id}
    request = TaskCreate(request_key='invalid-engine', tool_id=tool_id, input=raw, implementation_id=implementation)
    with pytest.raises(ToolError) as task_error:
        repo.create_task(p.id, request)
    with pytest.raises(ToolError) as model_error:
        compile_model(repo, p.id, graph)
    assert str(model_error.value) == str(task_error.value)
    assert repo.list_tasks(p.id) == [] and models.list_runs(p.id) == []
