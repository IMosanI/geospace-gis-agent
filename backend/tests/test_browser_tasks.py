"""Real unified browser tasks, fenced publication, recovery and mixed model execution."""
import base64
import copy
import sqlite3
from dataclasses import replace
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from app import workspace_api,browser_tasks,browser_results,browser_rasters
from app.main import app
from app.data import describe_collection
from app.workspace_models import ProjectCreate,LayerCreate,ResourceRef,TaskCreate,LayerUpdate
from app.workspace_store import WorkspaceStore,TaskOutputStore
from app.registry import dispatch
from app.builtin_modules.vector_operations import calculate
from app.model_builder.models import ModelGraph,ModelSave,ModelRunCreate
from app.model_builder.store import ModelRepository
from app.model_builder.runtime import advance_models
from generate_browser_raster_goldens import source_blob,attach,truth

FC={"type":"FeatureCollection","features":[{"type":"Feature","id":"synthetic","properties":{"name":"test"},
     "geometry":{"type":"Polygon","coordinates":[[[113,23],[113.01,23],[113.01,23.01],[113,23.01],[113,23]]]}}]}

@pytest.fixture
def setup(isolated_store,monkeypatch):
    repo=WorkspaceStore(isolated_store);project=repo.create_project(ProjectCreate(name="Unified browser synthetic"))
    d=describe_collection("Synthetic polygon",FC);repo.store.save_dataset(d,FC)
    project=repo.add_layer(project.id,LayerCreate(name=d.name,resource=ResourceRef(kind="dataset",id=d.id,version=d.version)))
    monkeypatch.setattr(workspace_api,"runner_for",lambda store:SimpleNamespace(repository=repo))
    with TestClient(app) as client: yield repo,project,client

def create(repo,project,client,*,impl="browser-geolibre",tool="vector.envelope",source=None,key="task-key"):
    body={"request_key":key,"tool_id":tool,"implementation_id":impl,"input":{"source":source or {"kind":"dataset","id":project.layers[0].resource.id}},"output_name":"Synthetic output"}
    response=client.post(f"/v1/projects/{project.id}/tasks",json=body)
    assert response.status_code==202,response.text
    return response.json()

def bridge(client,pid,tid,action,body=None):
    return client.post(f"/v1/projects/{pid}/tasks/{tid}/browser/{action}",json=body or {})

def claim(client,pid,tid):
    response=bridge(client,pid,tid,"claim");assert response.status_code==200,response.text
    return response.json()["lease_token"]

def result(token,operation="envelope",body=FC):
    return {"lease_token":token,"geojson":calculate(operation,body)}

def counts(repo):
    with repo.store._connect() as c:
        return tuple(c.execute("SELECT COUNT(*) FROM "+table).fetchone()[0] for table in
                     ("gis_tasks","runs","artifacts","gis_browser_receipts","raster_datasets"))

def forbid_handlers(monkeypatch):
    monkeypatch.setattr("app.registry.dispatch",lambda *a,**k:pytest.fail("browser must not dispatch"))
    for module in (browser_tasks,browser_results,browser_rasters):
        original=module.get_registration
        monkeypatch.setattr(module,"get_registration",lambda tool_id,_original=original:replace(
            _original(tool_id),handler=lambda *a,**k:pytest.fail("browser must not call handler")))

def expire(repo,tid):
    with repo.store._connect() as c:c.execute("UPDATE gis_tasks SET lease_until=0 WHERE id=?",(tid,))

def test_browser_task_freezes_versions_skips_service_and_lease_is_project_scoped(setup,monkeypatch):
    repo,p,client=setup;task=create(repo,p,client)
    assert task["status"]=="queued" and task["execution"]["location"]=="browser"
    assert task["execution"]["engine_version"]==task["execution"]["tool_version"]=="1.0.0"
    assert task["execution"]["sources"]["source"]["resource"]==p.layers[0].resource.model_dump(mode="json")
    assert repo.claim_task() is None
    forbid_handlers(monkeypatch)
    other=repo.create_project(ProjectCreate(name="Foreign"))
    assert bridge(client,other.id,task["id"],"claim").status_code==404
    token=claim(client,p.id,task["id"])
    assert bridge(client,p.id,task["id"],"claim").status_code==409
    assert bridge(client,p.id,task["id"],"input",{"lease_token":"wrong"}).status_code==409
    data=bridge(client,p.id,task["id"],"input",{"lease_token":token})
    assert data.status_code==200,data.text
    assert data.json()["computation"]["collections"]["source"]==FC
    assert bridge(client,p.id,task["id"],"heartbeat",{"lease_token":token}).json()["active"] is True
    assert bridge(client,p.id,task["id"],"result",result("wrong")).status_code==409

def test_browser_submit_same_task_atomic_idempotency_and_no_handler(setup,monkeypatch):
    repo,p,client=setup;task=create(repo,p,client);token=claim(client,p.id,task["id"])
    body=result(token);forbid_handlers(monkeypatch)
    first=bridge(client,p.id,task["id"],"result",body)
    assert first.status_code==200,first.text
    assert first.json()["id"]==task["id"] and first.json()["status"]=="succeeded"
    before=counts(repo);assert before==(1,1,1,1,0)
    assert len(repo.get_project(p.id).layers)==2
    repeat=bridge(client,p.id,task["id"],"result",body);assert repeat.json()==first.json()
    assert counts(repo)==before and len(repo.get_project(p.id).layers)==2
    changed=copy.deepcopy(body);changed["geojson"]["features"][0]["properties"]={"different":True}
    assert bridge(client,p.id,task["id"],"result",changed).status_code==409
    assert bridge(client,p.id,task["id"],"result",result("late-token")).status_code==409

def test_expired_browser_execution_reclaims_new_token_and_rejects_late_result(setup):
    repo,p,client=setup;task=create(repo,p,client);old=claim(client,p.id,task["id"]);expire(repo,task["id"])
    assert bridge(client,p.id,task["id"],"result",result(old)).status_code==409
    new=claim(client,p.id,task["id"]);assert new!=old
    assert repo.get_task(p.id,task["id"]).attempt==2
    assert bridge(client,p.id,task["id"],"result",result(old)).status_code==409
    assert bridge(client,p.id,task["id"],"result",result(new)).status_code==200

@pytest.mark.parametrize("running",[False,True])
def test_cancel_queued_and_running_prevents_publication(setup,running):
    repo,p,client=setup;task=create(repo,p,client);token=claim(client,p.id,task["id"]) if running else "never"
    cancelled=client.post(f"/v1/projects/{p.id}/tasks/{task['id']}/cancel")
    assert cancelled.json()["status"]==("cancelling" if running else "cancelled")
    assert bridge(client,p.id,task["id"],"result",result(token)).status_code==409
    if running:
        assert bridge(client,p.id,task["id"],"heartbeat",{"lease_token":token}).json()["active"] is False
    assert repo.get_task(p.id,task["id"]).status=="cancelled"
    assert counts(repo)==(1,0,0,0,0)

@pytest.mark.parametrize("change",["removed","version"])
def test_frozen_source_layer_changes_reject_claim_and_publication(setup,change):
    repo,p,client=setup;task=create(repo,p,client);token=claim(client,p.id,task["id"])
    with repo.store._connect() as c:
        project=repo._project(c,p.id)
        if change=="removed":project.layers=[]
        else:project.layers[0].resource.version="changed-version"
        repo._save_project(c,project)
    assert bridge(client,p.id,task["id"],"input",{"lease_token":token}).status_code==409
    assert bridge(client,p.id,task["id"],"result",result(token)).status_code==409
    expire(repo,task["id"])
    assert bridge(client,p.id,task["id"],"claim").status_code==409
    assert counts(repo)==(1,0,0,0,0)

def test_browser_receipt_and_staged_raster_roll_back_with_task_and_layer(setup,monkeypatch):
    repo,p,client=setup
    ref,binding=attach(repo,p.id,source_blob([[[8,2],[3,4]],[[2,8],[1,2]]]))
    data={"request":{"tool_id":"raster.index","input":{"source":ref,"index":"NDVI","band_a":1,"band_b":2}}}
    staged,_=truth(repo.store,data)
    body={"request_key":"raster-key","tool_id":"raster.index","implementation_id":"browser-raster",
          "input":data["request"]["input"]}
    response=client.post(f"/v1/projects/{p.id}/tasks",json=body);assert response.status_code==202,response.text
    tid=response.json()["id"];token=claim(client,p.id,tid)
    payload={"lease_token":token,"tiff_base64":base64.b64encode(staged.raster[1]).decode(),"metadata":staged.artifact["metadata"]}
    before=counts(repo);revision=repo.get_project(p.id).revision
    original=repo._save_task
    def fail(c,task,*a,**k):
        if task.status=="succeeded":
            assert c.execute("SELECT COUNT(*) FROM gis_browser_receipts").fetchone()[0]==1
            assert c.execute("SELECT COUNT(*) FROM raster_datasets").fetchone()[0]==2
            raise sqlite3.OperationalError("synthetic failure after receipt/raster insertion")
        return original(c,task,*a,**k)
    monkeypatch.setattr(repo,"_save_task",fail);forbid_handlers(monkeypatch)
    response=bridge(client,p.id,tid,"result",payload);assert response.status_code==503,response.text
    assert counts(repo)==before and repo.get_project(p.id).revision==revision
    assert repo.get_task(p.id,tid).status=="running"

def start_model(repo,p):
    models=ModelRepository(repo)
    graph=ModelGraph.model_validate({"version":1,"name":"Mixed two stage","nodes":[
      {"id":"in","kind":"input","layer_id":p.layers[0].id},
      {"id":"service","kind":"tool","tool_id":"vector.envelope","parameters":{}},
      {"id":"browser","kind":"tool","tool_id":"vector.centroid","implementation_id":"browser-jsts","parameters":{}},
      {"id":"out","kind":"output","label":"Only final layer"}],
      "edges":[{"id":"e1","source":"in","target":"service","target_port":"source"},
               {"id":"e2","source":"service","target":"browser","target_port":"source"},
               {"id":"e3","source":"browser","target":"out","target_port":"source"}]})
    model=models.save_model(p.id,ModelSave(graph=graph))
    run=models.create_run(p.id,ModelRunCreate(model_id=model.id,revision=model.revision,request_key="mixed-model"))
    for _ in range(4):advance_models(models)
    service,token=repo.claim_task()
    dispatch(service.request.tool_id,service.request.input,TaskOutputStore(repo,p.id,service.id,token),service.request.context,persist_failure=True)
    for _ in range(3):advance_models(models)
    browser=next(t for t in repo.list_tasks(p.id) if t.execution and t.execution["location"]=="browser")
    return models,run,browser

def test_mixed_model_internal_artifact_has_no_layer_and_only_final_output_published(setup,monkeypatch):
    repo,p,client=setup;models,run,task=start_model(repo,p)
    assert task.publish_layer is False and task.execution["sources"]["source"]["layer_id"] is None
    assert len(repo.get_project(p.id).layers)==1
    token=claim(client,p.id,task.id);forbid_handlers(monkeypatch)
    response=bridge(client,p.id,task.id,"input",{"lease_token":token});assert response.status_code==200,response.text
    fc=response.json()["computation"]["collections"]["source"]
    assert bridge(client,p.id,task.id,"result",result(token,operation="centroid",body=fc)).status_code==200
    assert len(repo.get_project(p.id).layers)==1
    for _ in range(4):advance_models(models)
    final=models.get_run(p.id,run.id)
    assert final.status=="succeeded" and len(final.outputs)==1
    assert len(repo.get_project(p.id).layers)==2
    assert final.outputs[0]["artifact_id"]==repo.get_task(p.id,task.id).artifact_id

def test_model_cancel_waiting_browser_task_skips_remaining_outputs(setup):
    repo,p,client=setup;models,run,task=start_model(repo,p)
    models.cancel_run(p.id,run.id);advance_models(models)
    assert models.get_run(p.id,run.id).status=="cancelled"
    assert repo.get_task(p.id,task.id).status=="cancelled"
    assert bridge(client,p.id,task.id,"claim").status_code==409
    assert len(repo.get_project(p.id).layers)==1

def test_manual_fallback_preserves_task_id_and_service_produces_result(setup):
    repo,p,client=setup;task=create(repo,p,client)
    fallback=bridge(client,p.id,task["id"],"fallback");assert fallback.status_code==200,fallback.text
    assert fallback.json()["id"]==task["id"]
    assert fallback.json()["execution"]["location"]=="gis-service"
    assert fallback.json()["execution"]["fallback_from"]=="browser-geolibre"
    assert bridge(client,p.id,task["id"],"claim").status_code==409
    service,token=repo.claim_task()
    from app.task_worker import run
    run(str(repo.store.path),p.id,service.id,token)
    completed=repo.get_task(p.id,service.id)
    assert completed.id==task["id"] and completed.status=="succeeded"
    record=repo.store.get_run(completed.run_id);assert record.implementation_id=="python"
    assert counts(repo)==(1,1,1,0,0)

@pytest.mark.parametrize("mutation",[
 lambda b:b.update(implementation_id="browser-unknown"),
 lambda b:b.update(implementation_id="browser-raster"),
 lambda b:b["input"].update(unregistered=1),
])
def test_unknown_or_wrong_implementation_and_schema_are_rejected(setup,mutation):
    repo,p,client=setup
    body={"request_key":"bad","tool_id":"vector.envelope","implementation_id":"browser-geolibre","input":{"source":{"kind":"dataset","id":p.layers[0].resource.id}}}
    mutation(body);response=client.post(f"/v1/projects/{p.id}/tasks",json=body)
    assert response.status_code in (409,422),response.text
    assert counts(repo)==(0,0,0,0,0)

def test_browser_http_budgets_and_invalid_payloads(setup):
    repo,p,client=setup;task=create(repo,p,client)
    root=f"/v1/projects/{p.id}/tasks/{task['id']}/browser"
    assert client.post(root+"/claim",json={"arbitrary":"field"}).status_code==422
    assert client.post(root+"/claim",content=b"x"*8193).status_code==413
    assert client.post(root+"/input",content=b"null").status_code==422
    assert client.post(root+"/result",content=b"x"*(9*1024*1024+1)).status_code==413
    assert client.post(f"/v1/projects/{p.id}/tasks",content=b"x"*(1024*1024+1)).status_code==413
    assert counts(repo)==(1,0,0,0,0)

def test_invalid_geometry_preflight_returns_422_not_server_error(setup):
    repo,p,client=setup
    body={"type":"FeatureCollection","features":[{"type":"Feature","properties":{},"geometry":{"type":"Point","coordinates":[113,23]}}]}
    descriptor=describe_collection("Single point",body);repo.store.save_dataset(descriptor,body)
    repo.add_layer(p.id,LayerCreate(name=descriptor.name,resource=ResourceRef(kind="dataset",id=descriptor.id,version=descriptor.version)))
    task=create(repo,p,client,source={"kind":"dataset","id":descriptor.id})
    token=claim(client,p.id,task["id"])
    response=bridge(client,p.id,task["id"],"input",{"lease_token":token})
    assert response.status_code==422,response.text
    assert counts(repo)==(1,0,0,0,0)

def test_raster_unified_input_reads_calibrated_frames_without_handler_and_enforces_pixel_budget(setup,monkeypatch):
    import numpy as np
    repo,p,client=setup
    def enqueue(blob,key):
        ref,_=attach(repo,p.id,blob)
        request={"request_key":key,"tool_id":"raster.index","implementation_id":"browser-raster",
                 "input":{"source":ref,"index":"NDVI","band_a":1,"band_b":2}}
        response=client.post(f"/v1/projects/{p.id}/tasks",json=request)
        assert response.status_code==202,response.text
        tid=response.json()["id"];return tid,claim(client,p.id,tid)
    small,token=enqueue(source_blob([[[8,2],[3,4]],[[2,8],[1,2]]],scales=(.1,.2),offsets=(.05,.1)),"small")
    large,large_token=enqueue(source_blob(np.ones((2,513,512))),"large")
    forbid_handlers(monkeypatch)
    response=bridge(client,p.id,small,"input",{"lease_token":token})
    assert response.status_code==200,response.text
    computation=response.json()["computation"]
    actual=np.frombuffer(base64.b64decode(computation["bands"][0]["values_base64"]),dtype="<f8")
    np.testing.assert_allclose(actual,[.85,.25,.35,.45])
    assert bridge(client,p.id,large,"input",{"lease_token":large_token}).status_code==413
    assert counts(repo)==(2,0,0,0,2)

def test_stored_resource_version_change_and_tool_upgrade_reject_frozen_claim(setup,monkeypatch):
    import json
    repo,p,client=setup;task=create(repo,p,client)
    with repo.store._connect() as c:
        row=c.execute("SELECT descriptor FROM datasets WHERE id=?",(p.layers[0].resource.id,)).fetchone()
        descriptor=json.loads(row[0]);descriptor["version"]="sha256:"+"0"*64
        c.execute("UPDATE datasets SET descriptor=? WHERE id=?",(json.dumps(descriptor),p.layers[0].resource.id))
    assert bridge(client,p.id,task["id"],"claim").status_code==409
    original=browser_tasks.get_registration
    monkeypatch.setattr(browser_tasks,"get_registration",lambda tool_id:replace(original(tool_id),spec=original(tool_id).spec.model_copy(update={"version":"future"})))
    assert bridge(client,p.id,task["id"],"claim").status_code==409

def test_running_model_cancel_discards_late_browser_result(setup):
    repo,p,client=setup;models,run,task=start_model(repo,p);token=claim(client,p.id,task.id)
    models.cancel_run(p.id,run.id)
    assert bridge(client,p.id,task.id,"result",result(token,"centroid")).status_code==409
    expire(repo,task.id);repo.recover_leases();advance_models(models)
    assert repo.get_task(p.id,task.id).status=="cancelled"
    assert models.get_run(p.id,run.id).status=="cancelled"
    assert len(repo.get_project(p.id).layers)==1

def test_release_wrong_token_cannot_change_task_and_release_allows_reclaim(setup):
    repo,p,client=setup;task=create(repo,p,client);token=claim(client,p.id,task["id"])
    response=bridge(client,p.id,task["id"],"release",{"lease_token":"wrong","outcome":"failed","error":"fake"})
    assert response.status_code==200 and response.json()["status"]=="running"
    response=bridge(client,p.id,task["id"],"release",{"lease_token":token,"outcome":"queued"})
    assert response.status_code==200 and response.json()["status"]=="queued"
    new=claim(client,p.id,task["id"]);assert new!=token
    assert bridge(client,p.id,task["id"],"fallback").status_code==409
