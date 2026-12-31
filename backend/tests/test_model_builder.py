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
        assert len(catalog['tools'])==92
        assert {'qgis.run','vector.buffer','vector.union','raster.calculator','raster.zonal','network.route','statistics.spatial','terrain.hydrology','raster.interpolate','raster.sample_points'} <= {t['id'] for t in catalog['tools']}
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


def test_shared_param_node_fanout_groups_notes_and_collapsed_roundtrip(setup):
    repo, models, p, _ = setup
    graph = ModelGraph.model_validate({
        'version': 1,
        'name': 'ComfyUI Shared Param Workflow',
        'nodes': [
            {'id': 'in', 'kind': 'input', 'layer_id': p.layers[0].id, 'position': {'x': 40, 'y': 80}},
            {'id': 'dist', 'kind': 'param', 'label': '统一缓冲半径', 'value_type': 'number', 'value': 150, 'position': {'x': 40, 'y': 260}},
            {'id': 'b1', 'kind': 'tool', 'tool_id': 'vector.buffer', 'parameters': {'unit': 'm'}, 'position': {'x': 360, 'y': 80}, 'collapsed': True},
            {'id': 'b2', 'kind': 'tool', 'tool_id': 'vector.buffer', 'parameters': {'unit': 'm'}, 'position': {'x': 360, 'y': 260}},
            {'id': 'join', 'kind': 'tool', 'tool_id': 'vector.intersection', 'parameters': {}, 'position': {'x': 700, 'y': 140}},
            {'id': 'out', 'kind': 'output', 'label': 'Shared Param Output', 'position': {'x': 1020, 'y': 140}},
        ],
        'edges': [
            {'id': 'e1', 'source': 'in', 'target': 'b1', 'target_port': 'source'},
            {'id': 'e2', 'source': 'in', 'target': 'b2', 'target_port': 'source'},
            {'id': 'ep1', 'source': 'dist', 'target': 'b1', 'target_port': 'distance'},
            {'id': 'ep2', 'source': 'dist', 'target': 'b2', 'target_port': 'distance'},
            {'id': 'ej1', 'source': 'b1', 'target': 'join', 'target_port': 'left'},
            {'id': 'ej2', 'source': 'b2', 'target': 'join', 'target_port': 'right'},
            {'id': 'eo', 'source': 'join', 'target': 'out', 'target_port': 'source'},
        ],
        'groups': [
            {'id': 'g1', 'title': '缓冲计算组', 'color': 'blue', 'position': {'x': 20, 'y': 20}, 'size': {'width': 640, 'height': 380}, 'note': '双分支共用半径'},
        ],
        'notes': [
            {'id': 'n1', 'title': '参数说明', 'text': '两个缓冲分支共享 150m 半径', 'color': 'amber', 'position': {'x': 20, 'y': 430}, 'size': {'width': 260, 'height': 130}},
        ],
    })
    saved = models.save_model(p.id, ModelSave(graph=graph))
    reloaded = models.get_model(p.id, saved.id)
    assert len(reloaded.graph.groups) == 1 and reloaded.graph.groups[0].title == '缓冲计算组'
    assert len(reloaded.graph.notes) == 1 and reloaded.graph.notes[0].text == '两个缓冲分支共享 150m 半径'
    assert reloaded.graph.nodes[2].collapsed is True

    run = models.create_run(p.id, ModelRunCreate(model_id=saved.id, revision=saved.revision, request_key='param-fanout'))
    assert run.tool_inputs['b1']['distance'] == 150
    assert run.tool_inputs['b2']['distance'] == 150
    result = drain(repo, models, run, limit=50)
    assert result.status == 'succeeded', result.error
    assert len(result.outputs) == 1 and result.outputs[0]['name'] == 'Shared Param Output'
    assert len(repo.list_tasks(p.id)) == 3


@pytest.mark.parametrize('case,fragment', [
    ('empty_value', '请填写共享参数'),
    ('type_mismatch', '参数类型不匹配'),
    ('data_port', '数据端口不能连接共享参数'),
    ('to_output', '共享参数只能连接到处理工具'),
    ('conflict', '同时设置了连接和固定参数'),
    ('dup_group', '分组 ID 重复'),
    ('dup_note', '备注 ID 重复'),
])
def test_invalid_param_and_org_graphs_rejected(setup, case, fragment):
    repo, _, p, _ = setup
    raw = {
        'version': 1,
        'name': 'Invalid Param Graph',
        'nodes': [
            {'id': 'in', 'kind': 'input', 'layer_id': p.layers[0].id},
            {'id': 'p1', 'kind': 'param', 'value_type': 'number', 'value': 100},
            {'id': 'buf', 'kind': 'tool', 'tool_id': 'vector.buffer', 'parameters': {'unit': 'm'}},
            {'id': 'out', 'kind': 'output', 'label': 'Out'},
        ],
        'edges': [
            {'id': 'e1', 'source': 'in', 'target': 'buf', 'target_port': 'source'},
            {'id': 'ep', 'source': 'p1', 'target': 'buf', 'target_port': 'distance'},
            {'id': 'eo', 'source': 'buf', 'target': 'out', 'target_port': 'source'},
        ],
    }
    if case == 'empty_value':
        raw['nodes'][1]['value'] = None
    elif case == 'type_mismatch':
        raw['nodes'][1].update(value_type='string', value='abc')
    elif case == 'data_port':
        raw['edges'][0] = {'id': 'e1', 'source': 'p1', 'target': 'buf', 'target_port': 'source'}
        raw['edges'][1] = {'id': 'ep', 'source': 'in', 'target': 'buf', 'target_port': 'source'}
        raw['edges'].pop(1)
        raw['nodes'][2]['parameters']['distance'] = 100
    elif case == 'to_output':
        raw['edges'][1] = {'id': 'ep', 'source': 'p1', 'target': 'out', 'target_port': 'source'}
        raw['edges'].pop(2)
        raw['nodes'][2]['parameters']['distance'] = 100
    elif case == 'conflict':
        raw['nodes'][2]['parameters']['distance'] = 50
    elif case == 'dup_group':
        g = {'id': 'g1', 'title': 'A', 'color': 'blue', 'position': {'x': 0, 'y': 0}, 'size': {'width': 200, 'height': 150}}
        raw['groups'] = [g, copy.deepcopy(g)]
    elif case == 'dup_note':
        n = {'id': 'n1', 'title': 'A', 'text': 'hi', 'color': 'amber', 'position': {'x': 0, 'y': 0}, 'size': {'width': 200, 'height': 120}}
        raw['notes'] = [n, copy.deepcopy(n)]
    with pytest.raises(GraphError, match=fragment):
        compile_model(repo, p.id, ModelGraph.model_validate(raw))


def test_param_node_strict_value_type_validation():
    from pydantic import ValidationError
    for bad in [
        {'id': 'p1', 'kind': 'param', 'value_type': 'integer', 'value': True},
        {'id': 'p1', 'kind': 'param', 'value_type': 'integer', 'value': 1.5},
        {'id': 'p1', 'kind': 'param', 'value_type': 'number', 'value': '100'},
        {'id': 'p1', 'kind': 'param', 'value_type': 'boolean', 'value': 1},
        {'id': 'p1', 'kind': 'param', 'value_type': 'string', 'value': 42},
    ]:
        with pytest.raises(ValidationError):
            ModelGraph.model_validate({'version': 1, 'name': 'Bad Param', 'nodes': [bad], 'edges': []})


def test_desktop_run_reviewed_inputs_guard_is_atomic_and_legacy_retry_kept(setup):
    from app.layer_resources import rebind
    from app.layer_resource_api import LayerRebind
    from app.workspace_store import version
    repo, models, p, graph = setup
    saved = models.save_model(p.id, ModelSave(graph=graph))
    old = p.layers[0].resource
    reviewed = dict(model_id=saved.id,revision=saved.revision,request_key="desktop-ok",expected_inputs={"in":old})
    allowed=models.create_run(p.id, ModelRunCreate(**reviewed))
    with pytest.raises(ToolError) as stale:
        models.create_run(p.id, ModelRunCreate(**{**reviewed,"request_key":"missing-binding","expected_inputs":{}}))
    assert stale.value.status_code == 409
    # Real source change on the same layer + model revision.
    geo={"type":"FeatureCollection","features":[{"type":"Feature","properties":{},"geometry":{"type":"Point","coordinates":[113.2,22.2]}}]}
    new=describe_collection("changed",geo);repo.store.save_dataset(new,geo)
    current=ResourceRef(kind="dataset",id=new.id,version=new.version)
    rebind(repo,p.id,p.layers[0].id,LayerRebind(revision=p.revision,expected_resource=old,resource=current))
    with pytest.raises(ToolError) as changed:
        models.create_run(p.id,ModelRunCreate(**{**reviewed,"request_key":"desktop-changed"}))
    assert changed.value.status_code == 409
    assert models.create_run(p.id,ModelRunCreate(**reviewed)).id == allowed.id
    with pytest.raises(ToolError) as reused:
        models.create_run(p.id,ModelRunCreate(**{**reviewed,"expected_inputs":{"in":current}}))
    assert reused.value.status_code == 409
    assert models.create_run(p.id,ModelRunCreate(**{**reviewed,"request_key":"updated","expected_inputs":{"in":current}})).resolved_inputs["in"] == current
    # Requests without the optional key must hash as they did before this release.
    legacy=ModelRunCreate(model_id=saved.id,revision=saved.revision,request_key="existing-client")
    run=models.create_run(p.id, legacy)
    with repo.store._connect() as c:
        hash_=c.execute("SELECT request_hash FROM gis_model_runs WHERE id=?",(run.id,)).fetchone()[0]
    assert hash_==version({"model_id":saved.id,"revision":saved.revision})


def test_completed_desktop_outputs_only_successful_current_publications(setup, monkeypatch):
    from app.layer_resources import rebind
    from app.layer_resource_api import LayerRebind
    from app.workspace_models import TaskCreate
    from app.desktop_outputs import completed_layers
    repo, models, p, graph = setup
    root='/v1/projects/'+p.id
    monkeypatch.setattr(workspace_api,'runner_for',lambda store:SimpleNamespace(repository=repo))
    client=TestClient(app)
    assert client.get(root+'/desktop-completed-outputs').json()=={"layers":[]}
    task=repo.create_task(p.id,TaskCreate(tool_id='vector.buffer',input={'source':{'kind':'dataset','id':p.layers[0].resource.id},'distance':25,'unit':'m'},request_key='desktop-buffer'))
    queued,token=repo.claim_task()
    dispatch(queued.request.tool_id,queued.request.input,TaskOutputStore(repo,p.id,queued.id,token),queued.request.context,persist_failure=True)
    task=repo.get_task(p.id,task.id)
    assert task.status=='succeeded' and task.output_layer_id
    def ids(): return {layer['id'] for layer in client.get(root+'/desktop-completed-outputs').json()['layers']}
    assert ids()=={task.output_layer_id}
    model,run,_=start(setup,key='desktop-model')
    result=drain(repo,models,run)
    assert result.status=='succeeded'
    final=result.outputs[0]['layer_id']
    assert ids()=={task.output_layer_id,final}
    # Model outputs can be created before terminal success; never advertise
    # cancelled / failed / still-running outputs or every intermediate task.
    with repo.store._connect() as c:
        c.execute("UPDATE gis_model_runs SET status='failed' WHERE id=?",(run.id,))
    assert ids()=={task.output_layer_id}
    project=repo.get_project(p.id)
    layer=next(layer for layer in project.layers if layer.id==task.output_layer_id)
    rebind(repo,p.id,layer.id,LayerRebind(revision=project.revision,expected_resource=layer.resource,resource=p.layers[0].resource))
    assert ids()==set()
    assert p.layers[0].id not in ids() and completed_layers(repo,repo.create_project(ProjectCreate(name="separate")).id)==[]


def test_desktop_explicit_review_never_silently_accepts_fixed_resource(setup):
    repo, models, project, graph = setup
    ref=project.layers[0].resource
    raw=graph.model_dump(mode="json")
    # Same resource as the input node, but a fixed tool binding rather than
    # the wire the desktop operator is authorizing.
    raw["edges"]=[e for e in raw["edges"] if e["source"]!="in"]
    raw["nodes"][1]["parameters"]["source"]={"kind":ref.kind,"id":ref.id}
    saved=models.save_model(project.id,ModelSave(graph=ModelGraph.model_validate(raw)))
    with pytest.raises(ToolError) as fixed:
        models.create_run(project.id,ModelRunCreate(model_id=saved.id,revision=1,request_key="fixed",expected_inputs={"in":ref}))
    assert fixed.value.status_code==409 and models.list_runs(project.id)==[]


def test_validation_receipt_pins_shared_ports_and_rejects_resource_changes_before_queue(setup):
    from app.layer_resources import rebind
    from app.layer_resource_api import LayerRebind
    repo, models, project, graph = setup
    raw = graph.model_dump(mode='json')
    raw['nodes'].append({'id': 'copy', 'kind': 'tool', 'tool_id': 'vector.query'})
    raw['edges'].append({'id': 'shared', 'source': 'in', 'target': 'copy', 'target_port': 'source'})
    model = models.save_model(project.id, ModelSave(graph=ModelGraph.model_validate(raw)))
    root = f'/v1/projects/{project.id}'
    with TestClient(app) as client:
        check = client.post(root+'/models/validate', json={'graph': raw, 'probe_engines': True}).json()
    receipt = check['input_review']
    old = project.layers[0].resource
    assert receipt['expected_inputs'] == {'in': old.model_dump(mode='json')}
    assert check['warnings'] == []
    assert len(check['resolved_inputs']) == 3
    request = ModelRunCreate(model_id=model.id, revision=1, request_key='first', **receipt)
    run = models.create_run(project.id, request)
    geo = {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [116, 29]}, 'properties': {}}]}
    new = describe_collection('New layer', geo)
    repo.store.save_dataset(new, geo)
    current = ResourceRef(kind='dataset', id=new.id, version=new.version)
    rebind(repo, project.id, project.layers[0].id,
           LayerRebind(revision=project.revision, expected_resource=old, resource=current))
    assert models.create_run(project.id, request).id == run.id
    for inputs in (receipt['expected_inputs'], {'in': current}, None):
        with pytest.raises(ToolError) as stale:
            models.create_run(project.id, ModelRunCreate(model_id=model.id, revision=1, request_key='changed',
                expected_inputs=inputs, expected_input_digest=receipt['expected_input_digest']))
        assert stale.value.status_code == 409
    assert len(models.list_runs(project.id)) == 1


def test_fixed_input_review_cannot_be_reused_for_another_model_definition(setup):
    repo, models, project, graph = setup
    raw = graph.model_dump(mode='json')
    raw['edges'] = raw['edges'][1:]
    ref = project.layers[0].resource
    raw['nodes'][1]['parameters']['source'] = {'kind': ref.kind, 'id': ref.id}
    saved = models.save_model(project.id, ModelSave(graph=ModelGraph.model_validate(raw)))
    with TestClient(app) as client:
        path = f'/v1/projects/{project.id}/models/validate'
        check = client.post(path, json=raw).json()
        receipt = check['input_review']
        [warning] = check['warnings']
        assert (warning['code'], warning['node_id'], warning['port']) == ('fixed_resource_input', 'buffer', 'source')
        assert check['input_names']['fixed:buffer:source'] in warning['message']
        assert ref.version.removeprefix('sha256:')[:12] in warning['message']
        assert set(receipt) == {'expected_input_digest'}
        raw['nodes'][1]['parameters']['distance'] = 200
        changed = client.post(path, json=raw).json()['input_review']
    with pytest.raises(ToolError) as conflict:
        models.create_run(project.id, ModelRunCreate(model_id=saved.id, revision=1, request_key='bad', **changed))
    assert conflict.value.status_code == 409 and not models.list_runs(project.id)
    run = models.create_run(project.id, ModelRunCreate(model_id=saved.id, revision=1, request_key='good', **receipt))
    assert run.resolved_inputs['fixed:buffer:source:'+ref.id].version == ref.version
