"""Project-scoped result display never becomes a second unbounded artifact API."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import workspace_api
from app.data import describe_collection
from app.main import app
from app.registry import dispatch
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef, TaskCreate
from app.workspace_store import WorkspaceStore, TaskOutputStore


@pytest.fixture
def presentation(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api, "runner_for", lambda _: SimpleNamespace(repository=repo))
    project = repo.create_project(ProjectCreate(name="Synthetic presentation test"))
    foreign = repo.create_project(ProjectCreate(name="Foreign project"))
    body = {"type":"FeatureCollection","features":[{"type":"Feature","properties":{"private":"NOT_FOR_CATALOG"},"geometry":{"type":"Point","coordinates":[116.1,29.2]}}]}
    descriptor = describe_collection("Synthetic points", body)
    repo.store.save_dataset(descriptor, body)
    project = repo.add_layer(project.id, LayerCreate(name="points",resource=ResourceRef(kind="dataset",id=descriptor.id,version=descriptor.version)))
    source = {"kind":"dataset","id":descriptor.id}
    def create(tool_id, data, name, *, publish=True, project_id=project.id):
        return repo.create_task(project_id,TaskCreate(request_key=str(uuid4()),tool_id=tool_id,input=data,output_name=name,publish_layer=publish,prompt="PRIVATE_PROMPT_NOT_FOR_CATALOG"))
    def execute(tool_id, data, name, **kwargs):
        task = create(tool_id,data,name,**kwargs)
        claimed, lease = repo.claim_task()
        assert claimed.id == task.id
        dispatch(tool_id,data,TaskOutputStore(repo,task.project_id,task.id,lease),task.request.context,task.request.prompt,persist_failure=True)
        result=repo.get_task(task.project_id,task.id)
        assert result.status=="succeeded"
        return result
    with TestClient(app) as client:
        yield client,repo,project,foreign,source,create,execute


def test_scoped_catalog_real_geometry_map_report_and_task_states(presentation):
    client,repo,project,foreign,source,create,execute = presentation
    vector = execute("vector.buffer",{"source":source,"distance":100,"unit":"m"},"Buffer")
    report = execute("data.describe",{"source":source},"Dataset overview")
    map_task = execute("map.thematic",{"source":source,"title":"Map","preset":"thumbnail","dpi":72,"legend":False,"north_arrow":False,"scalebar":False,"graticule":False,"fmt":"pdf"},"Paper map")
    queue = create("vector.buffer",{"source":source,"distance":100,"unit":"m"},"Queued")
    p = f"/v1/projects/{project.id}/assistant-results"
    before=repo.get_project(project.id).revision
    response=client.get(p)
    assert response.status_code==200
    assert response.headers["cache-control"]=="no-store"
    body=response.json()
    assert body["project_id"]==project.id and not body["truncated"]
    results={item["task_id"]:item for item in body["results"]}
    assert set(results)=={vector.id,report.id,map_task.id,queue.id}
    v=results[vector.id];assert v["kind"]=="vector" and v["resource"]["id"]==vector.artifact_id
    assert v["output_layer_id"]==vector.output_layer_id and v["metrics"][0]=={"label":"要素数","value":1}
    r=results[report.id];assert r["kind"]=="report" and r["output_layer_id"] is None
    assert {"label":"要素数","value":1} in r["metrics"]
    m=results[map_task.id]
    assert m["kind"]=="map" and m["format"]=="pdf" and m["resource"] is None
    assert client.get(m["preview_path"]).content.startswith(b"\x89PNG\r\n\x1a\n")
    file=client.get(m["download_path"]);assert file.content.startswith(b"%PDF-") and file.headers["content-disposition"].startswith("attachment;")
    assert client.get(m["download_path"].rsplit("/",1)[0]+"/svg").status_code==404
    q=results[queue.id];assert q["kind"]=="task" and q["status"]=="queued" and q["artifact_id"] is None
    assert client.get(p+"/"+queue.id+"/preview.png").status_code==404
    assert client.get(p+"/"+vector.id+"/preview.png").status_code==404
    f=f"/v1/projects/{foreign.id}/assistant-results"
    assert client.get(f).json()["results"]==[]
    assert client.get(f+"/"+map_task.id).status_code==404
    assert client.get(f+"/"+map_task.id+"/preview.png").status_code==404
    assert client.get(f+"/"+map_task.id+"/asset/pdf").status_code==404
    assert client.get(p+"/"+report.id).json()["result"]==r
    assert client.get("/v1/projects/no-such-project/assistant-results").status_code==404
    assert "NOT_FOR_CATALOG" not in response.text and "PRIVATE_PROMPT_NOT_FOR_CATALOG" not in response.text
    assert all("input" not in item and "geometry" not in item and "properties" not in item for item in body["results"])
    assert repo.get_project(project.id).revision==before
    # A removed layer must not remain a load affordance. Existing immutable
    # task receipt is still inspectable; we never silently recreate the layer.
    repo.update_layer(project.id,vector.output_layer_id,revision=before,delete=True)
    dead=client.get(p+"/"+vector.id).json()["result"]
    assert dead["artifact_id"]==vector.artifact_id and dead["resource"] is None and dead["output_layer_id"] is None


def test_catalog_limit_exact_historical_and_model_step_exclusion(presentation):
    client,repo,project,_,source,create,_=presentation
    ids=[create("vector.buffer",{"source":source,"distance":1,"unit":"m"},f"task {i}").id for i in range(43)]
    # Internal model steps are intentionally absent from standalone result
    # cards. The native published-model-output endpoint remains separate.
    with repo.store._connect() as c:
        c.execute("UPDATE gis_tasks SET record=json_set(record,'$.model_run_id','internal-model') WHERE id=?", (ids[-1],))
    p=f"/v1/projects/{project.id}/assistant-results"
    body=client.get(p).json();assert len(body["results"])==40 and body["truncated"]
    assert body["results"][0]["task_id"]==ids[-2]
    assert client.get(p+"/"+ids[0]).json()["result"]["task_id"]==ids[0]
    assert client.get(p+"/"+ids[-1]).status_code==404


def test_only_registered_map_media_and_primary_are_exposed(presentation):
    client,repo,project,_,source,_,execute=presentation
    task=execute("map.compose",{"source":source,"title":"Legacy SVG"},"Old map")
    p=f"/v1/projects/{project.id}/assistant-results/{task.id}"
    row=client.get(p).json()["result"]
    assert row["format"]=="svg" and row["preview_path"] is None
    assert client.get(row["download_path"]).content.startswith(b"<svg")
    assert client.get(p+"/asset/png").status_code==404
    # The record alone must not let a caller fetch bytes with unexpected media.
    with repo.store._connect() as c:
        c.execute("UPDATE artifact_assets SET media_type='text/html' WHERE artifact_id=? AND name='map.svg'", (task.artifact_id,))
    assert client.get(p).json()["result"]["download_path"] is None
    assert client.get(p+"/asset/svg").status_code==404


def test_bounded_aggregate_table_preview_real_otsu_excludes_raw_labels(presentation):
    import numpy as np
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin
    from app.raster_core import describe
    client,repo,project,_,source,_,execute=presentation
    values=np.array([[.1,.1,.8],[.1,.8,.8]],dtype="float32")
    with MemoryFile() as mem:
        with mem.open(driver="GTiff",width=3,height=2,count=1,dtype="float32",crs="EPSG:32650",transform=from_origin(410000,3250000,80,80)) as d:
            d.write(values,1)
        blob=mem.read()
    desc=describe(blob,"Synthetic classified raster")
    repo.store.save_raster(desc,blob)
    repo.add_layer(project.id,LayerCreate(name="Synthetic raster",resource=ResourceRef(kind="raster",id=desc.id,version=desc.version)))
    task=execute("raster.otsu",{"source":{"kind":"raster","id":desc.id},"band":1},"Threshold")
    p=f"/v1/projects/{project.id}/assistant-results"
    card=client.get(p+"/"+task.id).json()["result"];t=card["table_preview"]
    assert any('投影网格面积' in str(metric) for metric in card['metrics'])
    assert card['output_resource']['id']==task.artifact_id and card['output_resource']['version']
    assert t["columns"]==["category","pixel_count","area_km2","share_pct"]
    assert t["total_rows"]==2 and t["total_columns"]==5 and len(t["rows"])==2
    assert sum(row["pixel_count"] for row in t["rows"])==6
    assert sum(row["area_km2"] for row in t["rows"])==pytest.approx(6*80*80/1e6)
    assert all("label" not in row for row in t["rows"])
    assert "table_preview" not in client.get(p).json()["results"][0]
