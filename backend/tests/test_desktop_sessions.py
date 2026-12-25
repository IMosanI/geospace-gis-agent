"""Opt-in ephemeral contexts cannot change authoritative project state."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import workspace_api
from app.data import describe_collection
from app.desktop_sessions import DesktopSessions, MAX_LIVE_PER_PROJECT, MAX_SLOTS_PER_PROJECT
from app.main import app
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef
from app.workspace_store import WorkspaceStore


@pytest.fixture
def desktop(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    clock = [10.]
    repo.desktop_sessions = DesktopSessions(lambda: clock[0])
    monkeypatch.setattr(workspace_api, "runner_for", lambda _: SimpleNamespace(repository=repo))
    project = repo.create_project(ProjectCreate(name="Synthetic desktop test"))
    foreign = repo.create_project(ProjectCreate(name="Another project"))
    geo = {"type": "FeatureCollection", "features": [
        {"type":"Feature", "properties":{"private":"DO_NOT_SEND"}, "geometry":{"type":"Point","coordinates":[115,29]}}]}
    ds = describe_collection("points", geo)
    repo.store.save_dataset(ds, geo)
    project = repo.add_layer(project.id, LayerCreate(name="points", resource=ResourceRef(kind="dataset",id=ds.id,version=ds.version)))
    return TestClient(app), repo, project, foreign, clock


def update(**kw):
    value = {"host":"qgis","host_version":"3.40.6-Bratislava","sequence":1,
             "active_layer":{"id":"native-1","name":"观测站点","kind":"vector","crs":"EPSG:32650",
                             "feature_count":6,"selected_count":2,"fields":[{"name":"站点","type":"String"}]},
             "view":{"crs":"EPSG:4326","extent":[115,28,117,30]},"capabilities":["context","model.run"]}
    return {**value,**kw}


def test_opt_in_context_is_metadata_only_scoped_and_transient(desktop):
    client, repo, project, foreign, clock = desktop
    p = "/v1/projects/" + project.id
    f = "/v1/projects/" + foreign.id
    path = p + "/desktop-sessions/" + str(uuid4())
    assert client.get(p + "/desktop-sessions").json() == {"sessions":[]}
    assert "desktop_sessions" not in client.get(p + "/context").json()
    assert client.post(path, json=update()).json()["binding_state"] == "unbound"
    current = client.get(p).json()
    assert current == project.model_dump(mode="json")
    for detail in ("summary","full"):
        context = client.get(p + "/context?detail=" + detail).json()["desktop_sessions"]
        assert len(context) == 1 and "DO_NOT_SEND" not in str(context)
        assert context[0]["active_layer"]["selected_count"] == 2
        assert context[0]["updated_at"].endswith("+00:00")
    assert client.get(f + "/desktop-sessions").json() == {"sessions":[]}
    assert "desktop_sessions" not in client.get(f + "/context").json()
    # A fresh service/repository does not resume desktop metadata from disk.
    assert WorkspaceStore(repo.store).desktop_sessions.list(project) == []
    assert repo.list_tasks(project.id) == []


def test_order_retry_close_and_expiry(desktop):
    client, repo, project, _, clock = desktop
    root = "/v1/projects/" + project.id + "/desktop-sessions"
    path = root + "/" + str(uuid4())
    first = client.post(path, json=update()).json()
    clock[0] += 2
    assert client.post(path,json=update()).json() == first
    assert client.post(path,json=update(host="arcgis-pro",sequence=2)).status_code == 409
    assert client.post(path,json=update(active_layer=None)).status_code == 409
    assert client.post(path,json=update(sequence=2)).status_code == 200
    assert client.post(path,json=update(sequence=1)).status_code == 409
    clock[0] += 91
    assert client.get(root).json() == {"sessions":[]}
    assert client.post(path,json=update(sequence=3)).status_code == 409
    other = root + "/" + str(uuid4())
    assert client.post(other,json=update()).status_code == 200
    assert client.post(other+"/close",json={}).json() == {"closed":True}
    assert client.post(other+"/close",json={}).json() == {"closed":True}
    assert client.post(other,json=update(sequence=2)).status_code == 409
    never_published = root + "/" + str(uuid4())
    assert client.post(never_published+"/close",json={}).status_code == 200
    assert client.post(never_published,json=update()).status_code == 409
    assert client.get(root).json() == {"sessions":[]}


def test_binding_checked_dynamically_and_no_authority_over_foreign_projects(desktop):
    client, repo, project, foreign, _ = desktop
    p = "/v1/projects/" + project.id
    sid = str(uuid4())
    layer = project.layers[0]
    current = {"geospace_layer_id":layer.id, "geospace_resource_version":layer.resource.version}
    payload = update()
    payload["active_layer"].update(current)
    assert client.post(p+"/desktop-sessions/"+sid,json=payload).json()["binding_state"] == "matched"
    assert client.get(p+"/layers/"+layer.id+"/content").json()["resource"] == layer.resource.model_dump(mode="json")
    other = "/v1/projects/"+foreign.id+"/desktop-sessions/"+sid
    assert client.post(other,json=payload).json()["binding_state"] == "stale"
    assert client.post(other+"/close",json={}).status_code == 200
    assert client.get(p+"/desktop-sessions").json()["sessions"][0]["binding_state"] == "matched"
    assert client.delete(p+"/layers/"+layer.id+"?revision="+str(project.revision)).status_code == 200
    assert client.get(p+"/desktop-sessions").json()["sessions"][0]["binding_state"] == "stale"


def test_validation_bounds_and_no_rejected_value_echo(desktop):
    client, _, project, _, _ = desktop
    root = "/v1/projects/" + project.id + "/desktop-sessions"
    path = root + "/" + str(uuid4())
    for invalid in (
        update(sequence=True), update(sequence=0), update(host="unregistered"),
        update(host_version="http://user:secret@host"),
        update(view={"crs":"EPSG:4326","extent":[0,0,1,0]}),
        update(view={"crs":"EPSG:4326","extent":[True,0,1,2]}),
        update(view={"crs":"urn:private/wkt","extent":[0,0,1,2]}),
        update(capabilities=["x"]*17), update(uri="postgres://server"),
        update(active_layer={**update()["active_layer"],"name":"C:\\Users\\secret"}),
        update(active_layer={**update()["active_layer"],"fields":[{"name":"x","type":"text"}]*33}),
        update(active_layer={**update()["active_layer"],"geospace_layer_id":"unpaired"}),
        update(active_layer={**update()["active_layer"],"selected_count":9}),
        update(active_layer={**update()["active_layer"],"features":[1,2,3]}),
    ):
        r = client.post(path,json=invalid)
        assert r.status_code == 422 and "secret" not in r.text
    assert client.post(path,content=b" "*16385).status_code == 413
    assert client.post(path+"/close",json={"secret":"no"}).status_code == 422
    assert client.post(root+"/user-chosen-key",json=update()).status_code == 422
    assert client.post("/v1/projects/not-found/desktop-sessions/"+str(uuid4()),json=update()).status_code == 404
    assert client.get(root).json()["sessions"] == []


def test_capacity_does_not_evict_recent_tombstones(desktop):
    client, _, project, _, clock = desktop
    root = "/v1/projects/"+project.id+"/desktop-sessions/"
    keys = [root+str(uuid4()) for _ in range(MAX_SLOTS_PER_PROJECT+1)]
    for key in keys[:MAX_LIVE_PER_PROJECT]:
        assert client.post(key,json=update()).status_code == 200
    assert client.post(keys[MAX_LIVE_PER_PROJECT],json=update()).status_code == 429
    for key in keys[:MAX_SLOTS_PER_PROJECT]:
        assert client.post(key+"/close",json={}).status_code == 200
    assert client.post(keys[-1],json=update()).status_code == 429
    assert client.post(keys[0],json=update()).status_code == 409
    clock[0] += 181
    assert client.post(keys[-1],json=update()).status_code == 200
