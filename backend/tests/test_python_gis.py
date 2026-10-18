"""Real dedicated Python workers: approval, resource provenance, outputs and interruption."""
import time
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app import workspace_api
from app.main import app
from app.registry import dispatch,ToolError
from app.schemas import GeoContext
from app.store import Store
from app.workspace_store import WorkspaceStore,now,version
from app.workspace_models import TaskCreate,ProjectCreate
from app.python_gis import confirm,BoundedText,LOG_LIMIT,EnvironmentInput,environment
from app.task_runtime import TaskRunner
from test_workspace_api import dataset_layer


@pytest.fixture
def repo(isolated_store):return WorkspaceStore(isolated_store)


def submit(repo,project,code='print("GIS就绪")\nresult={"count":2}',**kwargs):
    input={'code':code,**kwargs}
    return repo.create_task(project.id,TaskCreate(request_key=str(uuid4()),tool_id='python.run',input=input))


def wait(repo,task,seconds=20):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        saved=repo.get_task(task.project_id,task.id)
        if saved.status in ('succeeded','failed','cancelled'):return saved
        time.sleep(.06)
    raise AssertionError('task did not settle')


def execute(repo,task):
    confirm(repo,task.project_id,task.id,task.execution['review_hash'])
    runner=TaskRunner(repo).start()
    try:return wait(repo,task)
    finally:runner.stop()


def test_requires_review_and_no_synchronous_bypass(repo):
    project=repo.create_project(ProjectCreate(name='scripts'))
    task=submit(repo,project)
    assert task.execution['confirmed'] is False and repo.claim_task() is None
    with pytest.raises(ToolError,match='人工确认'):
        dispatch('python.run',{'code':'print(123)'},repo.store,GeoContext())
    with pytest.raises(ToolError,match='已变化'):
        confirm(repo,project.id,task.id,'0'*64)
    assert repo.claim_task() is None
    approved=confirm(repo,project.id,task.id,task.execution['review_hash'])
    assert approved.execution['confirmed'] is True
    assert confirm(repo,project.id,task.id,task.execution['review_hash']).id==task.id
    claimed=repo.claim_task();assert claimed[0].id==task.id


def test_environment_and_bounded_logs():
    info,_=environment(EnvironmentInput(),None)
    assert info['python_version'] and info['packages']['rasterio'] and info['os_sandbox'] is False
    log=BoundedText();log.write('a'*LOG_LIMIT)
    for _ in range(1000):log.write('xyz')
    assert len(log.parts)==1 and log.truncated and len(log.text())<LOG_LIMIT+30


def test_real_report_worker(repo,monkeypatch):
    monkeypatch.setenv("GIS_TEST_SECRET","synthetic-do-not-copy")
    project=repo.create_project(ProjectCreate(name='report'))
    task=execute(repo,submit(repo,project,'import os\nprint("GIS输出")\nresult={"ok": True, "secret_present": "GIS_TEST_SECRET" in os.environ}'))
    assert task.status=='succeeded',task.error
    body=repo.store.get_artifact(task.artifact_id)[0]
    assert body['type']=='PythonReport' and body['result']=={'ok':True,'secret_present':False}
    assert 'GIS输出' in body['metadata']['python']['stdout'] and task.output_layer_id is None
    assert not (repo.store.path.parent/'python-tasks'/task.id).exists()


def test_real_vector_input_output_and_reusable_layer(repo):
    project=repo.create_project(ProjectCreate(name='vector'))
    layer,_,_=dataset_layer(repo,project.id)
    code='import json\nfrom pathlib import Path\nsource=json.loads(Path(inputs[0]).read_text())\nsource["features"]=source["features"][:1]\nPath(output_path).write_text(json.dumps(source))\nprint("selected",len(source["features"]))'
    task=execute(repo,submit(repo,project,code,inputs=[layer.resource.model_dump(mode='json')],output_kind='vector'))
    assert task.status=='succeeded',task.error
    body=repo.store.get_artifact(task.artifact_id)[0]
    assert len(body['features'])==1 and task.output_layer_id
    assert body['metadata']['sources'][0]['id']==layer.resource.id
    assert body['metadata']['python']['stdout'].strip()=='selected 1'
    result=repo.layer_content(project.id,task.output_layer_id)
    assert result['kind']=='vector' and len(result['geojson']['features'])==1


def test_foreign_stale_and_removed_input(repo):
    project=repo.create_project(ProjectCreate(name='project'));other=repo.create_project(ProjectCreate(name='other'))
    layer,_,_=dataset_layer(repo,other.id)
    with pytest.raises(ToolError,match='本工程|belong'):
        submit(repo,project,inputs=[layer.resource.model_dump(mode='json')])
    layer,_,_=dataset_layer(repo,project.id)
    ref=layer.resource.model_dump(mode='json');ref['version']='wrong'
    with pytest.raises(ToolError,match='本工程'):
        submit(repo,project,inputs=[ref])
    task=submit(repo,project,inputs=[layer.resource.model_dump(mode='json')])
    current=repo.get_project(project.id);repo.update_layer(project.id,layer.id,revision=current.revision,delete=True)
    with pytest.raises(ToolError,match='source layer'):
        confirm(repo,project.id,task.id,task.execution['review_hash'])


@pytest.mark.parametrize('code,output_kind,expected',[
    ('raise ValueError("bad data")','report','bad data'),
    ('import sys\nsys.exit(2)','report','退出码'),
    ('print("missing output")','vector','output_path'),
    ('from pathlib import Path\nPath(output_path).write_text("not json")','vector','JSON'),
    ('print("raster missing")','raster','output_path'),
])
def test_real_script_failures(repo,code,output_kind,expected):
    project=repo.create_project(ProjectCreate(name='fail'))
    task=execute(repo,submit(repo,project,code,output_kind=output_kind))
    assert task.status=='failed' and expected.lower() in task.error.lower(),task.error
    assert task.output_layer_id is None and len(repo.get_project(project.id).layers)==0


def test_timeout_and_cancel(repo):
    project=repo.create_project(ProjectCreate(name='timeout'))
    task=submit(repo,project,'while True: pass',timeout=1)
    result=execute(repo,task)
    assert result.status=='failed' and 'timeout' in result.error
    task=submit(repo,project,'import time\ntime.sleep(60)''')
    confirm(repo,project.id,task.id,task.execution['review_hash']);runner=TaskRunner(repo).start()
    try:
        until=time.monotonic()+10
        while repo.get_task(project.id,task.id).status!='running' and time.monotonic()<until:time.sleep(.05)
        repo.cancel_task(project.id,task.id)
        assert wait(repo,task).status=='cancelled'
    finally:runner.stop()
    assert not (repo.store.path.parent/'python-tasks'/task.id).exists()


def test_interrupted_execution_does_not_replay(repo):
    project=repo.create_project(ProjectCreate(name='interrupted'))
    task=submit(repo,project)
    confirm(repo,project.id,task.id,task.execution['review_hash']);claimed,token=repo.claim_task()
    with repo.store._connect() as c:c.execute('UPDATE gis_tasks SET lease_until=? WHERE id=?',((now()-timedelta(seconds=10)).timestamp(),task.id))
    repo.recover_leases();assert repo.get_task(project.id,task.id).status=='failed'
    assert repo.claim_task() is None


def test_confirmation_http_strict_contract(repo,monkeypatch):
    project=repo.create_project(ProjectCreate(name='http'));task=submit(repo,project)
    monkeypatch.setattr(workspace_api,'runner_for',lambda store:SimpleNamespace(repository=repo))
    with TestClient(app) as client:
        url='/v1/projects/'+project.id+'/tasks/'+task.id+'/confirm-python'
        assert client.post(url,json={'review_hash':'wrong'}).status_code==422
        assert client.post(url,json={'review_hash':task.execution['review_hash'],'code':'overwritten'}).status_code==422
        result=client.post(url,json={'review_hash':task.execution['review_hash']})
        assert result.status_code==200 and result.json()['execution']['confirmed']
        assert client.get('/v1/projects/'+project.id+'/python/environment').json()['review_required']


def test_real_raster_preserves_grid_crs_and_calibration(repo):
    import numpy as np
    from app.raster_core import describe,opened
    from app.workspace_models import LayerCreate,ResourceRef
    from test_raster_display import source
    descriptor,blob=source()
    repo.store.save_raster(descriptor,blob)
    project=repo.create_project(ProjectCreate(name='raster'))
    state=repo.add_layer(project.id,LayerCreate(name='calibrated',resource=ResourceRef(kind='raster',id=descriptor.id,version=descriptor.version)))
    ref=state.layers[0].resource.model_dump(mode='json')
    code="""import shutil
shutil.copyfile(inputs[0],output_path)
print('TIFF copied')"""
    task=execute(repo,submit(repo,project,code,inputs=[ref],output_kind='raster'))
    assert task.status=='succeeded',task.error
    body=repo.store.get_artifact(task.artifact_id)[0]
    saved,new_blob=repo.store.get_raster(body['raster']['id'])
    assert saved.crs==descriptor.crs and saved.transform==descriptor.transform
    assert saved.bands==descriptor.bands and saved.bounds==descriptor.bounds
    assert new_blob==blob and task.output_layer_id


def test_restart_pending_requires_review_and_shutdown_fails_running(repo):
    project=repo.create_project(ProjectCreate(name='restart'))
    pending=submit(repo,project)
    reopened=WorkspaceStore(Store(repo.store.path))
    assert reopened.claim_task() is None
    task=submit(repo,project,'''import time
time.sleep(60)''')
    confirm(repo,project.id,task.id,task.execution['review_hash']);runner=TaskRunner(repo).start()
    until=time.monotonic()+10
    while repo.get_task(project.id,task.id).status!='running' and time.monotonic()<until:time.sleep(.05)
    runner.stop()
    assert repo.get_task(project.id,task.id).status=='failed'
    assert reopened.claim_task() is None


def test_python_component_disable_and_model_exclusion(repo):
    from app.extensions import synchronize
    from app.model_builder.compiler import model_catalog
    project=repo.create_project(ProjectCreate(name='disable'));task=submit(repo,project)
    synchronize(repo.store,['python.gis'])
    with pytest.raises(ToolError,match='组件已关闭'):
        confirm(repo,project.id,task.id,task.execution['review_hash'])
    with pytest.raises(ToolError,match='组件已关闭'):
        submit(repo,project)
    synchronize(repo.store,[])
    assert {'python.run','python.env'}<={item['id'] for item in model_catalog(repo.store)['excluded']}
