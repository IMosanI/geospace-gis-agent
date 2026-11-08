from concurrent.futures import ThreadPoolExecutor
import pytest
from app.data import describe_collection
from app.model_builder.models import ModelGraph,ModelSave,ModelRunCreate
from app.model_builder.store import ModelRepository
from app.model_builder.runtime import advance_models,MAX_PARALLEL_STEPS
from app.registry import dispatch,ToolError
from app.store import Store
from app.workspace_models import ProjectCreate,LayerCreate,ResourceRef
from app.workspace_store import WorkspaceStore,TaskOutputStore


@pytest.fixture
def model(isolated_store):
    repo=WorkspaceStore(isolated_store);models=ModelRepository(repo)
    p=repo.create_project(ProjectCreate(name='Parallel model fixture'))
    geo={'type':'FeatureCollection','features':[{'type':'Feature','properties':{},'geometry':{'type':'Point','coordinates':[114.17,22.32]}}]}
    d=describe_collection('Source',geo);repo.store.save_dataset(d,geo)
    p=repo.add_layer(p.id,LayerCreate(name='source',resource=ResourceRef(kind='dataset',id=d.id,version=d.version)))
    graph=ModelGraph.model_validate({'name':'Three branches with join','nodes':[
        {'id':'input','kind':'input','layer_id':p.layers[0].id},
        *[{'id':name,'kind':'tool','tool_id':'vector.buffer','parameters':{'distance':distance,'unit':'m'}} for name,distance in [('a',100),('b',200),('c',300)]],
        {'id':'join','kind':'tool','tool_id':'vector.intersection','parameters':{}},
        {'id':'out','kind':'output'}],
        'edges':[*[{'id':'e'+name,'source':'input','target':name,'target_port':'source'} for name in ['a','b','c']],
                 {'id':'ja','source':'a','target':'join','target_port':'left'},
                 {'id':'jb','source':'b','target':'join','target_port':'right'},
                 {'id':'out','source':'join','target':'out','target_port':'source'}]})
    saved=models.save_model(p.id,ModelSave(graph=graph))
    run=models.create_run(p.id,ModelRunCreate(model_id=saved.id,revision=1,request_key='parallel'))
    return repo,models,p,run


def execute(repo,task,token):
    return dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,task.project_id,task.id,token),task.request.context)


def ready(models):
    for _ in range(4):advance_models(models)


def test_parallel_capacity_dependencies_and_only_final_output(model):
    repo,models,p,run=model;ready(models)
    current=models.get_run(p.id,run.id);steps={step.id:step for step in current.steps}
    assert len(repo.list_tasks(p.id))==MAX_PARALLEL_STEPS==2
    assert steps['c'].waiting_reason=='capacity' and steps['join'].waiting_reason=='dependencies'
    one,token_one=repo.claim_task();two,token_two=repo.claim_task()
    execute(repo,one,token_one);advance_models(models)
    tasks=repo.list_tasks(p.id)
    assert len(tasks)==3 and sum(task.status in ('queued','running') for task in tasks)==2
    assert len(repo.get_project(p.id).layers)==1
    execute(repo,two,token_two)
    # Durable coordinator recovery preserves queued branch identities and leases.
    reloaded=WorkspaceStore(Store(repo.store.path,recover_workflows=False));models=ModelRepository(reloaded)
    for _ in range(20):
        advance_models(models)
        while claimed:=reloaded.claim_task():execute(reloaded,*claimed)
        if models.get_run(p.id,run.id).status=='succeeded':break
    final=models.get_run(p.id,run.id)
    assert final.status=='succeeded' and len(final.outputs)==1
    assert len(reloaded.list_tasks(p.id))==4 and len(reloaded.get_project(p.id).layers)==2
    assert len({layer.style.color for layer in reloaded.get_project(p.id).layers})==2


def test_failed_branch_cancels_running_sibling_and_fences_late_result(model):
    repo,models,p,run=model;ready(models)
    first,token=repo.claim_task();second,other_token=repo.claim_task()
    repo.settle(p.id,first.id,token,'failed','synthetic branch failure');advance_models(models)
    current=models.get_run(p.id,run.id)
    assert current.status=='cancelling' and 'synthetic branch failure' in current.error
    assert repo.get_task(p.id,second.id).status=='cancelling'
    with pytest.raises(ToolError):execute(repo,second,other_token)
    repo.settle(p.id,second.id,other_token,'cancelled');advance_models(models)
    final=models.get_run(p.id,run.id)
    assert final.status=='failed' and final.outputs==[]
    assert len(repo.list_tasks(p.id))==2 and len(repo.get_project(p.id).layers)==1


def test_multiple_coordinators_admit_each_branch_once_and_cancel_all(model):
    repo,models,p,run=model
    with ThreadPoolExecutor(4) as pool:list(pool.map(lambda _:advance_models(models),range(12)))
    tasks=repo.list_tasks(p.id);assert len(tasks)==2
    assert len({task.request.request_key for task in tasks})==2
    repo.claim_task();repo.claim_task();models.cancel_run(p.id,run.id);advance_models(models)
    assert all(task.status=='cancelling' for task in repo.list_tasks(p.id))
    assert all(step.status=='skipped' for step in models.get_run(p.id,run.id).steps if step.task_id is None and step.kind!='input')
