"""Durable GIS workspaces: isolation, CAS, atomic publication and worker fencing."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import threading
import time

import pytest
from fastapi.testclient import TestClient
from pyproj import Geod

from app import workspace_api
from app.data import describe_collection
from app.main import app
from app.registry import ToolError, dispatch
from app.store import Store, get_store
from app.workspace_models import (
    LayerCreate, ProjectCreate, ResourceRef, TaskCreate,
)
from app.workspace_store import TaskOutputStore, WorkspaceStore


@pytest.fixture
def repo(isolated_store):
    return WorkspaceStore(isolated_store)


@pytest.fixture
def api(monkeypatch):
    # HTTP validation tests must not race a worker; the integration test below
    # deliberately uses the real runner and its subprocess instead.
    monkeypatch.setattr(workspace_api, "runner_for",
                        lambda store: SimpleNamespace(repository=WorkspaceStore(store)))
    with TestClient(app) as client:
        yield client


def project(repo, name="Synthetic GIS project"):
    return repo.create_project(ProjectCreate(name=name))


def buffer_request(key="buffer-1", **changes):
    payload = {
        "request_key": key, "tool_id": "vector.buffer",
        "input": {"coordinate": [114.1694, 22.3193], "distance": 1, "unit": "km"},
        "output_name": "1 km buffer",
    }
    payload.update(changes)
    return TaskCreate.model_validate(payload)


def dataset_layer(repo, project_id, name="Synthetic points"):
    body = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "point-1", "properties": {"name": "Synthetic point"},
         "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]}}
    ]}
    descriptor = describe_collection(name, body)
    repo.store.save_dataset(descriptor, body)
    state = repo.add_layer(project_id, LayerCreate(
        name=name, resource=ResourceRef(kind="dataset", id=descriptor.id, version=descriptor.version),
    ))
    return state.layers[-1], descriptor, body


def claimed_buffer(repo):
    state = project(repo)
    task = repo.create_task(state.id, buffer_request())
    running, token = repo.claim_task()
    assert running.id == task.id and running.status == "running"
    return state, running, token, TaskOutputStore(repo, state.id, task.id, token)


def execute(task, sink):
    return dispatch(task.request.tool_id, task.request.input, sink,
                    task.request.context, task.request.prompt, persist_failure=True)


def expire(repo, task_id):
    with repo.store._connect() as connection:
        connection.execute("UPDATE gis_tasks SET lease_until=0 WHERE id=?", (task_id,))


def assert_no_publication(repo, project_id, task_id):
    task = repo.get_task(project_id, task_id)
    assert task.run_id is None and task.artifact_id is None and task.output_layer_id is None
    assert repo.get_project(project_id).layers == []
    with repo.store._connect() as connection:
        for table in ("runs", "artifacts", "artifact_assets", "raster_datasets"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_project_layer_crud_cas_order_and_reload(api, repo):
    response = api.post("/v1/projects", json={"name": "  GIS project  "})
    assert response.status_code == 201
    state = response.json()
    pid = state["id"]
    assert state["name"] == "GIS project" and state["revision"] == 1
    assert api.get("/v1/projects").json()["projects"] == [state]
    first, _, body = dataset_layer(repo, pid, "first")
    second, _, _ = dataset_layer(repo, pid, "second")
    state = api.get(f"/v1/projects/{pid}").json()
    assert state["revision"] == 3
    order = [second.id, first.id]
    update = {"revision": 3, "layer_order": order,
              "view": {"center": [114.17, 22.32], "zoom": 12, "basemap": "blank"}}
    response = api.patch(f"/v1/projects/{pid}", json=update)
    assert response.status_code == 200
    state = response.json()
    assert state["revision"] == 4
    assert [item["id"] for item in state["layers"]] == order
    assert api.patch(f"/v1/projects/{pid}", json=update).status_code == 409
    for invalid in ([first.id], [first.id, first.id], [first.id, "foreign-layer"]):
        assert api.patch(f"/v1/projects/{pid}", json={"revision": 4, "layer_order": invalid}).status_code == 422
        assert api.get(f"/v1/projects/{pid}").json() == state
    response = api.patch(f"/v1/projects/{pid}/layers/{first.id}", json={
        "revision": 4, "name": "renamed", "visible": False,
        "style": {"color": "#123456", "opacity": 0.25},
    })
    assert response.status_code == 200
    state = response.json()
    assert state["layers"][1]["visible"] is False
    assert state["layers"][1]["style"]["opacity"] == 0.25
    assert api.delete(f"/v1/projects/{pid}/layers/{first.id}?revision=4").status_code == 409
    content = api.get(f"/v1/projects/{pid}/layers/{first.id}/content")
    assert content.status_code == 200 and content.json()["geojson"] == body
    reloaded = WorkspaceStore(Store(repo.store.path, recover_workflows=False))
    assert reloaded.get_project(pid).model_dump(mode="json") == state
    response = api.delete(f"/v1/projects/{pid}/layers/{first.id}?revision=5")
    assert response.status_code == 200 and response.json()["revision"] == 6
    assert [layer["id"] for layer in response.json()["layers"]] == [second.id]
    assert api.get(f"/v1/projects/{pid}/layers/{first.id}/content").status_code == 404


def test_project_context_resolves_vector_metadata_without_features(api, repo):
    state, task, _, sink = claimed_buffer(repo)
    execute(task, sink)
    dataset, descriptor, _ = dataset_layer(repo, state.id)
    saved = api.get(f"/v1/projects/{state.id}").json()
    response = api.get(f"/v1/projects/{state.id}/context")
    assert response.status_code == 200
    context = response.json()
    assert {key: value for key, value in context.items() if key not in {"layers","connections","earthengine_scenes"}} == {
        key: value for key, value in saved.items() if key != "layers"
    }
    assert [layer["id"] for layer in context["layers"]] == [layer["id"] for layer in saved["layers"]]
    for metadata, original in zip(context["layers"], saved["layers"]):
        assert {key: metadata[key] for key in original} == original
        assert metadata["kind"] == "vector"
        assert "geojson" not in metadata and "features" not in metadata
        assert "features" not in metadata["descriptor"] and "pixels" not in metadata["descriptor"]
    result, source = context["layers"]
    assert source["id"] == dataset.id
    assert source["descriptor"] == descriptor.model_dump(mode="json")
    assert source["descriptor"]["fields"] == [{"name": "name", "type": "string"}]
    assert source["descriptor"]["feature_count"] == 1
    assert source["descriptor"]["geometry_types"] == ["Point"]
    assert source["descriptor"]["bbox"] == [114.1694, 22.3193, 114.1694, 22.3193]
    assert result["descriptor"]["id"] == result["resource"]["id"]
    assert result["descriptor"]["geometry_types"] == ["Polygon"]
    assert {field["name"] for field in result["descriptor"]["fields"]} >= {"distance_m"}
    assert result["descriptor"]["created_at"] == repo.store.get_run(
        repo.get_task(state.id, task.id).run_id
    ).created_at.isoformat()
    assert api.get(f"/v1/projects/{state.id}").json() == saved


def test_project_context_empty_and_unknown_project(api, repo):
    state = project(repo)
    assert api.get(f"/v1/projects/{state.id}/context").json() == {**state.model_dump(mode="json"),"connections":[],"earthengine_scenes":[]}
    assert api.get("/v1/projects/missing-project/context").status_code == 404


@pytest.mark.parametrize("failure,status", [("missing", 404), ("version", 409)])
def test_project_context_marks_unavailable_pinned_resource_without_fabricated_metadata(api, repo, failure, status):
    state = project(repo)
    _, descriptor, _ = dataset_layer(repo, state.id)
    before = repo.get_project(state.id).model_dump(mode="json")
    with repo.store._connect() as connection:
        if failure == "missing":
            connection.execute("DELETE FROM datasets WHERE id=?", (descriptor.id,))
        else:
            descriptor.version = "replacement-version"
            connection.execute("UPDATE datasets SET descriptor=? WHERE id=?", (
                descriptor.model_dump_json(), descriptor.id,
            ))
    response = api.get(f"/v1/projects/{state.id}/context")
    assert response.status_code == 200
    item = response.json()["layers"][0]
    assert item["availability"] == ("missing" if status == 404 else "version_mismatch")
    assert "descriptor" not in item and item["source_error"]
    assert api.get(f"/v1/projects/{state.id}").json() == before


def test_layer_resource_version_rejected_without_project_mutation(api, repo):
    state = project(repo)
    layer, descriptor, _ = dataset_layer(repo, state.id)
    before = repo.get_project(state.id).model_dump(mode="json")
    response = api.post(f"/v1/projects/{state.id}/layers", json={
        "name": "stale", "resource": {"kind": "dataset", "id": descriptor.id, "version": "wrong-version"},
    })
    assert response.status_code == 409
    assert repo.get_project(state.id).model_dump(mode="json") == before
    # Content checks the pinned version too, rather than silently substituting
    # a changed resource behind an already saved layer.
    with repo.store._connect() as connection:
        descriptor.version = "replacement-version"
        connection.execute("UPDATE datasets SET descriptor=? WHERE id=?", (descriptor.model_dump_json(), descriptor.id))
    assert api.get(f"/v1/projects/{state.id}/layers/{layer.id}/content").status_code == 409


@pytest.mark.parametrize("tool_id,input_kind", [
    ("vector.buffer", "source"), ("data.describe", "source"), ("data.describe", "dataset_id"),
])
def test_task_cannot_use_another_projects_resource(api, repo, tool_id, input_kind):
    owner, other = project(repo, "owner"), project(repo, "other")
    _, descriptor, _ = dataset_layer(repo, owner.id)
    raw_input = ({"source": {"kind": "dataset", "id": descriptor.id}} if input_kind == "source"
                 else {"dataset_id": descriptor.id})
    if tool_id == "vector.buffer":
        raw_input.update(distance=100, unit="m")
    request = {"request_key": "foreign-resource", "tool_id": tool_id, "input": raw_input}
    response = api.post(f"/v1/projects/{other.id}/tasks", json=request)
    assert response.status_code == 422 and "belong" in response.text
    assert repo.list_tasks(other.id) == []
    assert api.post(f"/v1/projects/{owner.id}/tasks", json=request).status_code == 202


def test_layer_task_and_event_ids_are_scoped_to_project(api, repo):
    owner, other = project(repo, "owner"), project(repo, "other")
    layer, _, _ = dataset_layer(repo, owner.id)
    task = repo.create_task(owner.id, buffer_request())
    assert api.get(f"/v1/projects/{other.id}/layers/{layer.id}/content").status_code == 404
    assert api.patch(f"/v1/projects/{other.id}/layers/{layer.id}", json={"revision": 1, "visible": False}).status_code == 404
    assert api.delete(f"/v1/projects/{other.id}/layers/{layer.id}?revision=1").status_code == 404
    for suffix in ("", "/events"):
        assert api.get(f"/v1/projects/{other.id}/tasks/{task.id}{suffix}").status_code == 404
    assert api.post(f"/v1/projects/{other.id}/tasks/{task.id}/cancel").status_code == 404
    assert api.get(f"/v1/projects/{other.id}/tasks").json() == {"tasks": []}
    assert repo.get_task(owner.id, task.id).status == "queued"
    assert repo.get_project(other.id).revision == 1


def test_task_request_key_idempotency_conflict_and_event_cursor(api, repo):
    owner, other = project(repo), project(repo, "other")
    payload = buffer_request().model_dump(mode="json")
    url = f"/v1/projects/{owner.id}/tasks"
    first, duplicate = api.post(url, json=payload), api.post(url, json=payload)
    assert first.status_code == duplicate.status_code == 202
    assert first.json() == duplicate.json()
    task_id = first.json()["id"]
    changed = {**payload, "input": {**payload["input"], "distance": 2}}
    assert api.post(url, json=changed).status_code == 409
    assert len(repo.list_tasks(owner.id)) == 1
    assert api.post(f"/v1/projects/{other.id}/tasks", json=payload).status_code == 202
    events_url = f"{url}/{task_id}/events"
    events = api.get(events_url).json()["events"]
    assert [event["status"] for event in events] == ["queued"]
    assert api.get(events_url, params={"after": events[-1]["sequence"]}).json() == {"events": []}
    assert api.post(f"{url}/{task_id}/cancel").json()["status"] == "cancelled"
    tail = api.get(events_url, params={"after": events[-1]["sequence"]}).json()["events"]
    assert [event["status"] for event in tail] == ["cancelled"]
    assert tail[0]["sequence"] > events[-1]["sequence"]
    assert api.get(events_url, params={"after": -1}).status_code == 422
    assert api.post(f"{url}/{task_id}/cancel").json()["status"] == "cancelled"
    assert len(repo.task_events(owner.id, task_id)) == 2


def test_running_cancel_fences_result_and_settles_without_publication(repo):
    state, task, token, sink = claimed_buffer(repo)
    assert repo.cancel_task(state.id, task.id).status == "cancelling"
    assert repo.heartbeat(task.id, token) is False
    with pytest.raises(ToolError, match="cancelled") as caught:
        execute(task, sink)
    assert caught.value.status_code == 409
    repo.settle(state.id, task.id, token, "failed", "late failure")
    assert repo.get_task(state.id, task.id).status == "cancelled"
    assert repo.get_task(state.id, task.id).error is None
    assert [event.status for event in repo.task_events(state.id, task.id)] == ["queued", "running", "cancelling", "cancelled"]
    assert_no_publication(repo, state.id, task.id)


def test_expired_lease_cannot_be_revived_or_settled_by_old_worker(repo):
    state, task, token, sink = claimed_buffer(repo)
    expire(repo, task.id)
    before_events = repo.task_events(state.id, task.id)
    assert repo.heartbeat(task.id, token) is False
    repo.settle(state.id, task.id, token, "failed", "expired worker")
    assert repo.get_task(state.id, task.id).status == "running"
    assert repo.task_events(state.id, task.id) == before_events
    with pytest.raises(ToolError, match="lease expired"):
        execute(task, sink)
    assert_no_publication(repo, state.id, task.id)


def test_restart_recovers_lease_and_fences_previous_attempt(repo):
    state, task, old_token, old_sink = claimed_buffer(repo)
    expire(repo, task.id)
    restarted = WorkspaceStore(Store(repo.store.path, recover_workflows=False))
    replacement, new_token = restarted.claim_task()
    assert replacement.id == task.id and replacement.attempt == 2 and new_token != old_token
    assert restarted.claim_task() is None
    assert restarted.heartbeat(task.id, old_token) is False
    before_events = restarted.task_events(state.id, task.id)
    restarted.settle(state.id, task.id, old_token, "failed", "old attempt")
    assert restarted.task_events(state.id, task.id) == before_events
    with pytest.raises(ToolError, match="lease expired"):
        execute(task, old_sink)
    assert_no_publication(restarted, state.id, task.id)
    run = execute(replacement, TaskOutputStore(restarted, state.id, task.id, new_token))
    completed = restarted.get_task(state.id, task.id)
    assert completed.status == "succeeded" and completed.run_id == run.id
    assert [event.status for event in restarted.task_events(state.id, task.id)] == ["queued", "running", "queued", "running", "succeeded"]
    terminal_events = restarted.task_events(state.id, task.id)
    restarted.settle(state.id, task.id, new_token, "failed", "worker exited")
    assert restarted.task_events(state.id, task.id) == terminal_events
    assert restarted.cancel_task(state.id, task.id).status == "succeeded"


def test_expired_cancelling_task_is_cancelled_without_retry(repo):
    state, task, token, _ = claimed_buffer(repo)
    repo.cancel_task(state.id, task.id)
    expire(repo, task.id)
    assert repo.claim_task() is None
    cancelled = repo.get_task(state.id, task.id)
    assert cancelled.status == "cancelled" and cancelled.attempt == 1
    assert repo.heartbeat(task.id, token) is False
    assert_no_publication(repo, state.id, task.id)


@pytest.mark.parametrize("stage", ["run", "project", "task"])
def test_publication_failure_rolls_back_every_record(repo, monkeypatch, stage):
    state, task, _, sink = claimed_buffer(repo)
    events = repo.task_events(state.id, task.id)
    target, method = (sink, "_save_run_in") if stage == "run" else (repo, "_save_" + stage)
    original = getattr(target, method)

    def fail_after_write(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("injected publication failure")

    monkeypatch.setattr(target, method, fail_after_write)
    with pytest.raises(RuntimeError, match="injected publication failure"):
        execute(task, sink)
    assert_no_publication(repo, state.id, task.id)
    assert repo.get_project(state.id).revision == 1
    assert repo.get_task(state.id, task.id).status == "running"
    assert repo.task_events(state.id, task.id) == events


@pytest.mark.parametrize("tool_id,kind", [("data.describe", "DatasetSummary"), ("map.compose", "MapLayout")])
def test_nonspatial_results_persist_without_creating_layers(repo, tool_id, kind):
    state = project(repo)
    original_layer, descriptor, _ = dataset_layer(repo, state.id)
    raw_input = {"source": {"kind": "dataset", "id": descriptor.id}}
    if tool_id == "map.compose":
        raw_input.update(title="Synthetic map", legend="Synthetic points")
    task = repo.create_task(state.id, buffer_request(tool_id=tool_id, input=raw_input))
    task, token = repo.claim_task()
    run = execute(task, TaskOutputStore(repo, state.id, task.id, token))
    result = repo.get_task(state.id, task.id)
    assert result.status == "succeeded" and result.run_id == run.id
    assert result.output_layer_id is None
    assert repo.store.get_artifact(result.artifact_id)[0]["type"] == kind
    assert [layer.id for layer in repo.get_project(state.id).layers] == [original_layer.id]
    assert repo.get_project(state.id).revision == 2
    if kind == "MapLayout":
        asset = repo.store.get_asset(result.artifact_id, "map.svg")
        assert asset is not None and b"<svg" in asset[0]
    with pytest.raises(ToolError, match="only vector or raster"):
        repo.add_layer(state.id, LayerCreate(name="nonspatial", resource=ResourceRef(
            kind="artifact", id=result.artifact_id, version="unused",
        )))


def test_http_real_buffer_subprocess_and_restart_readback(repo, isolated_store):
    # The runner executes app.task_worker in a separate interpreter with the
    # exact same private DB. Polling has a deadline and waits between attempts.
    with TestClient(app) as client:
        created = client.post("/v1/projects", json={"name": "Durable buffer"})
        assert created.status_code == 201
        pid = created.json()["id"]
        response = client.post(f"/v1/projects/{pid}/tasks", json=buffer_request().model_dump(mode="json"))
        assert response.status_code == 202
        task_id = response.json()["id"]
        deadline = time.monotonic() + 30
        waiter = threading.Event()
        while True:
            response = client.get(f"/v1/projects/{pid}/tasks/{task_id}")
            assert response.status_code == 200
            task = response.json()
            if task["status"] in ("succeeded", "failed", "cancelled"):
                break
            assert time.monotonic() < deadline, task
            waiter.wait(0.05)
        assert task["status"] == "succeeded", task
        saved_project = client.get(f"/v1/projects/{pid}").json()
        assert saved_project["revision"] == 2 and len(saved_project["layers"]) == 1
        layer = saved_project["layers"][0]
        assert layer["id"] == task["output_layer_id"] and layer["name"] == "1 km buffer"
        assert layer["resource"]["kind"] == "artifact" and layer["resource"]["id"] == task["artifact_id"]
        content_url = f"/v1/projects/{pid}/layers/{layer['id']}/content"
        content = client.get(content_url).json()
        assert client.get(content_url).json() == content
        assert content["descriptor"]["id"] == task["artifact_id"]
        assert content["descriptor"]["created_at"] == repo.store.get_run(task["run_id"]).created_at.isoformat()
        artifact = content["geojson"]["features"][0]
        assert artifact["geometry"]["type"] == "Polygon"
        assert artifact["properties"]["distance_m"] == 1000
        ring = artifact["geometry"]["coordinates"][0]
        assert len(ring) == 129 and ring[0] == ring[-1]
        geod = Geod(ellps="WGS84")
        for longitude, latitude in ring[::16]:
            _, _, distance = geod.inv(114.1694, 22.3193, longitude, latitude)
            assert abs(distance - 1000) < 0.02
        saved_run = client.get(f"/v1/runs/{task['run_id']}").json()
        saved_artifact = client.get(f"/v1/artifacts/{task['artifact_id']}").json()
        saved_events = client.get(f"/v1/projects/{pid}/tasks/{task_id}/events").json()
        assert [event["status"] for event in saved_events["events"]] == ["queued", "running", "succeeded"]
    restarted = Store(isolated_store.path, recover_workflows=False)
    app.dependency_overrides[get_store] = lambda: restarted
    try:
        with TestClient(app) as client:
            assert client.get(f"/v1/projects/{pid}").json() == saved_project
            assert client.get(f"/v1/projects/{pid}/tasks/{task_id}").json() == task
            assert client.get(content_url).json() == content
            assert client.get(f"/v1/runs/{task['run_id']}").json() == saved_run
            assert client.get(f"/v1/artifacts/{task['artifact_id']}").json() == saved_artifact
            assert client.get(f"/v1/projects/{pid}/tasks/{task_id}/events").json() == saved_events
    finally:
        app.dependency_overrides[get_store] = lambda: isolated_store


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e400"])
def test_task_rejects_nonfinite_json_numbers_before_enqueue(api, repo, number):
    state = project(repo)
    body = ('{"request_key":"nonfinite","tool_id":"vector.buffer",'
            '"input":{"coordinate":[114.17,22.32],"distance":' + number + ',"unit":"m"}}')
    response = api.post(f"/v1/projects/{state.id}/tasks", content=body,
                        headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert repo.list_tasks(state.id) == []


def test_task_cannot_reference_another_projects_output_artifact(api, repo):
    owner, task, _, sink = claimed_buffer(repo)
    run = execute(task, sink)
    other = project(repo, "other")
    response = api.post(f"/v1/projects/{other.id}/tasks", json={
        "request_key": "foreign-artifact", "tool_id": "data.describe",
        "input": {"source": {"kind": "artifact", "id": run.artifact_id}},
    })
    assert response.status_code == 422
    assert repo.list_tasks(other.id) == []
    response = api.post(f"/v1/projects/{owner.id}/tasks", json={
        "request_key": "own-artifact", "tool_id": "data.describe",
        "input": {"source": {"kind": "artifact", "id": run.artifact_id}},
    })
    assert response.status_code == 202


def test_map_asset_and_task_event_roll_back_on_publication_failure(repo, monkeypatch):
    state = project(repo)
    layer, descriptor, _ = dataset_layer(repo, state.id)
    task = repo.create_task(state.id, buffer_request(tool_id="map.compose", input={
        "source": {"kind": "dataset", "id": descriptor.id}, "title": "Synthetic map", "legend": "points",
    }))
    task, token = repo.claim_task()
    before = repo.task_events(state.id, task.id)
    original = repo._save_task

    def fail_after_task_write(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("injected task event failure")

    monkeypatch.setattr(repo, "_save_task", fail_after_task_write)
    with pytest.raises(RuntimeError, match="injected task event failure"):
        execute(task, TaskOutputStore(repo, state.id, task.id, token))
    with repo.store._connect() as connection:
        for table in ("runs", "artifacts", "artifact_assets"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert repo.get_task(state.id, task.id).status == "running"
    assert repo.get_task(state.id, task.id).artifact_id is None
    assert repo.task_events(state.id, task.id) == before
    assert [item.id for item in repo.get_project(state.id).layers] == [layer.id]


def test_http_get_after_restart_resumes_persisted_queued_task(repo, isolated_store):
    state = project(repo)
    task = repo.create_task(state.id, buffer_request())
    restarted = Store(isolated_store.path, recover_workflows=False)
    app.dependency_overrides[get_store] = lambda: restarted
    try:
        with TestClient(app) as client:
            deadline = time.monotonic() + 30
            waiter = threading.Event()
            while True:
                response = client.get(f"/v1/projects/{state.id}/tasks/{task.id}")
                assert response.status_code == 200
                result = response.json()
                if result["status"] in ("succeeded", "failed", "cancelled"):
                    break
                assert time.monotonic() < deadline, result
                waiter.wait(0.05)
            assert result["status"] == "succeeded", result
            assert result["attempt"] == 1 and result["output_layer_id"] is not None
            assert len(client.get(f"/v1/projects/{state.id}").json()["layers"]) == 1
    finally:
        app.dependency_overrides[get_store] = lambda: isolated_store


def test_failed_gis_task_persists_run_without_output_artifact_or_layer(repo):
    state = project(repo)
    original_layer, descriptor, _ = dataset_layer(repo, state.id)
    request = buffer_request(tool_id="vector.query", input={
        "dataset_id": descriptor.id, "field": "missing-field", "operator": "eq", "value": "x",
    })
    task = repo.create_task(state.id, request)
    task, token = repo.claim_task()
    run = execute(task, TaskOutputStore(repo, state.id, task.id, token))
    failed = repo.get_task(state.id, task.id)
    assert run.status == failed.status == "failed"
    assert "unknown field" in failed.error
    assert failed.run_id == run.id and repo.store.get_run(run.id) == run
    assert failed.artifact_id is None and failed.output_layer_id is None
    assert [layer.id for layer in repo.get_project(state.id).layers] == [original_layer.id]
    assert repo.get_project(state.id).revision == 2
    with repo.store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
    assert [event.status for event in repo.task_events(state.id, task.id)] == ["queued", "running", "failed"]


def test_queued_cancel_is_terminal_and_cannot_be_claimed(repo):
    state = project(repo)
    task = repo.create_task(state.id, buffer_request())
    assert repo.cancel_task(state.id, task.id).status == "cancelled"
    assert repo.claim_task() is None
    assert repo.get_task(state.id, task.id).attempt == 0
    assert_no_publication(repo, state.id, task.id)


def test_task_request_body_limit_and_invalid_json_do_not_enqueue(api, repo):
    state = project(repo)
    url = f"/v1/projects/{state.id}/tasks"
    assert api.post(url, content=b"x" * (1024 * 1024 + 1)).status_code == 413
    assert api.post(url, content=b'{"request_key":').status_code == 422
    assert repo.list_tasks(state.id) == []


def test_concurrent_runners_claim_one_task_only_once(repo):
    state = project(repo)
    task = repo.create_task(state.id, buffer_request())
    ready = threading.Barrier(2)

    def claim():
        ready.wait(timeout=5)
        return repo.claim_task()

    with ThreadPoolExecutor(max_workers=2) as runners:
        futures = [runners.submit(claim) for _ in range(2)]
        results = [future.result(timeout=10) for future in futures]
    claimed = [result for result in results if result is not None]
    assert len(claimed) == 1
    assert claimed[0][0].id == task.id
    assert repo.get_task(state.id, task.id).attempt == 1
    assert [event.status for event in repo.task_events(state.id, task.id)] == ["queued", "running"]


def test_raster_task_layer_preserves_selected_band_two_preview(api, repo):
    import numpy as np
    from rasterio.transform import from_origin
    from app.raster_core import describe, encode

    values = np.array([[[1, 2], [3, 4]], [[10, 20], [30, 40]]], dtype="float32")
    blob = encode(values, np.ones((2, 2), dtype=bool),
                  from_origin(114.16, 22.34, .001, .001), "EPSG:4326")
    descriptor = describe(blob, "Synthetic two-band raster")
    repo.store.save_raster(descriptor, blob)
    state = project(repo)
    state = repo.add_layer(state.id, LayerCreate(name=descriptor.name, resource=ResourceRef(
        kind="raster", id=descriptor.id, version=descriptor.version,
    )))
    assert descriptor.count == 2
    queued = repo.create_task(state.id, buffer_request(tool_id="raster.stats", input={
        "source": {"kind": "raster", "id": descriptor.id}, "band": 2,
    }, output_name="Band two statistics"))
    task, token = repo.claim_task()
    assert task.id == queued.id
    run = execute(task, TaskOutputStore(repo, state.id, task.id, token))
    completed = repo.get_task(state.id, task.id)
    assert run.status == completed.status == "succeeded"
    assert completed.run_id == run.id and completed.output_layer_id is not None
    artifact, _ = repo.store.get_artifact(completed.artifact_id)
    assert artifact["type"] == "RasterResult"
    assert artifact["metadata"]["selected_band"] == 2
    assert artifact["metadata"]["mean"] == pytest.approx(25)
    assert artifact["preview"]["url"] == f"/v1/rasters/{descriptor.id}/preview.png?band=2"
    assert artifact["preview"]["bounds"] == pytest.approx([114.16, 22.338, 114.162, 22.34])
    content = repo.layer_content(state.id, completed.output_layer_id)
    assert content["kind"] == "raster"
    assert content["descriptor"]["id"] == descriptor.id
    assert content["preview_url"] == artifact["preview"]["url"]
    assert content["bounds"] == artifact["preview"]["bounds"]
    assert len(repo.get_project(state.id).layers) == 2
    assert repo.get_project(state.id).revision == 3
    restarted = WorkspaceStore(Store(repo.store.path, recover_workflows=False))
    assert restarted.layer_content(state.id, completed.output_layer_id) == content
    response = api.get(f"/v1/projects/{state.id}/context")
    assert response.status_code == 200
    layers = response.json()["layers"]
    assert [layer["kind"] for layer in layers] == ["raster", "raster"]
    assert [layer["resource"]["kind"] for layer in layers] == ["artifact", "raster"]
    for layer in layers:
        assert layer["descriptor"] == descriptor.model_dump(mode="json")
        assert layer["descriptor"]["count"] == 2
        assert [band["index"] for band in layer["descriptor"]["bands"]] == [1, 2]
        assert [band["mean"] for band in layer["descriptor"]["bands"]] == [2.5, 25]
        assert "pixels" not in layer and "pixels" not in layer["descriptor"]
        assert "features" not in layer and "geojson" not in layer


def test_idempotent_task_retry_survives_input_layer_deletion(api, repo):
    state = project(repo)
    layer, descriptor, _ = dataset_layer(repo, state.id)
    url = f"/v1/projects/{state.id}/tasks"
    payload = buffer_request(tool_id="data.describe", input={
        "source": {"kind": "dataset", "id": descriptor.id},
    }).model_dump(mode="json")
    accepted = api.post(url, json=payload)
    assert accepted.status_code == 202
    original = accepted.json()
    events = repo.task_events(state.id, original["id"])
    response = api.delete(f"/v1/projects/{state.id}/layers/{layer.id}?revision=2")
    assert response.status_code == 200 and response.json()["layers"] == []
    retry = api.post(url, json=payload)
    assert retry.status_code == 202
    assert retry.json() == original
    assert repo.task_events(state.id, original["id"]) == events
    assert len(repo.list_tasks(state.id)) == 1
    assert api.post(url, json={**payload, "output_name": "different input"}).status_code == 409
    assert api.post(url, json={**payload, "request_key": "new-request"}).status_code == 422
    assert len(repo.list_tasks(state.id)) == 1


def test_runner_recovers_after_one_transient_sqlite_claim_error(repo, monkeypatch):
    import sqlite3
    from app.task_runtime import TaskRunner

    state = project(repo)
    task = repo.create_task(state.id, buffer_request())
    original_claim = repo.claim_task
    injected = threading.Event()
    calls = 0

    def fail_first_claim(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            injected.set()
            raise sqlite3.OperationalError("injected transient database lock")
        return original_claim(*args, **kwargs)

    monkeypatch.setattr(repo, "claim_task", fail_first_claim)
    runner = TaskRunner(repo).start()
    try:
        assert injected.wait(timeout=5), "runner did not reach the injected claim failure"
        deadline = time.monotonic() + 30
        waiter = threading.Event()
        while True:
            assert runner._thread.is_alive(), "transient SQLite error killed the runner"
            result = repo.get_task(state.id, task.id)
            if result.status in ("succeeded", "failed", "cancelled"):
                break
            assert time.monotonic() < deadline, result
            waiter.wait(0.05)
        assert calls >= 2
        assert result.status == "succeeded", result
        assert result.attempt == 1 and result.output_layer_id is not None
        assert repo.store.get_run(result.run_id).status == "succeeded"
        artifact, _ = repo.store.get_artifact(result.artifact_id)
        assert artifact["geometry"]["type"] == "Polygon"
        assert artifact["properties"]["distance_m"] == 1000
        assert [event.status for event in repo.task_events(state.id, task.id)] == ["queued", "running", "succeeded"]
        assert runner._thread.is_alive()
    finally:
        runner.stop()
    assert not runner._thread.is_alive()


def test_task_output_is_above_existing_layers(repo):
    state = project(repo)
    first, _, _ = dataset_layer(repo, state.id, 'Opaque cover')
    second, _, _ = dataset_layer(repo, state.id, 'Existing layer')
    task = repo.create_task(state.id, buffer_request())
    task, token = repo.claim_task()
    execute(task, TaskOutputStore(repo, state.id, task.id, token))
    result = repo.get_task(state.id, task.id)
    layers = repo.get_project(state.id).layers
    assert [layer.id for layer in layers] == [result.output_layer_id, first.id, second.id]
    assert layers[0].visible


def test_project_view_defaults_to_blank_and_persists_satellite_basemap(api):
    created = api.post("/v1/projects", json={"name": "Basemap test"})
    assert created.status_code == 201
    state = created.json()
    assert state["view"]["basemap"] == "blank"
    updated = api.patch(
        f"/v1/projects/{state['id']}",
        json={"revision": state["revision"], "view": {"basemap": "satellite", "mode": "3d"}},
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["view"]["basemap"] == "satellite"
    assert body["view"]["mode"] == "3d"
    assert api.get(f"/v1/projects/{state['id']}").json()["view"]["basemap"] == "satellite"
