"""New browser engines publish only versioned, bound 2D operation results."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import workspace_api
from app.builtin_modules.vector_operations import calculate
from app.data import describe_collection
from app.main import app
from app.workspace_models import LayerCreate, ProjectCreate, ResourceRef
from app.workspace_store import WorkspaceStore


def fc(kind="Polygon", coordinates=None):
    if coordinates is None:
        coordinates = [[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]]]
    return {"type": "FeatureCollection", "features": [{"type": "Feature", "id": "source",
            "geometry": {"type": kind, "coordinates": coordinates}, "properties": {"n": None, "flag": True}}]}


@pytest.fixture
def setup(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api, "runner_for", lambda store: SimpleNamespace(repository=repo))
    project = repo.create_project(ProjectCreate(name="Browser operations synthetic"))

    def add(body):
        nonlocal project
        descriptor = describe_collection("Synthetic", body)
        isolated_store.save_dataset(descriptor, body)
        project = repo.add_layer(project.id, LayerCreate(name="Synthetic", resource=ResourceRef(kind="dataset", id=descriptor.id, version=descriptor.version)))
        layer = project.layers[-1]
        return {"kind": "dataset", "id": descriptor.id}, {"layer_id": layer.id, "resource": layer.resource.model_dump()}

    with TestClient(app) as client:
        yield repo, project.id, add, client


def payload(operation, add, body=None, mask=None):
    body = fc() if body is None else body
    reference, binding = add(body)
    data, sources = {"source": reference}, {"source": binding}
    if operation == "difference":
        mask = fc() if mask is None else mask
        reference, binding = add(mask)
        data["mask"], sources["mask"] = reference, binding
    return {"request": {"request_key": "synthetic-key", "tool_id": "vector." + operation,
                        "implementation_id": "browser-geolibre" if operation in {"convex_hull", "envelope", "explode"} else "browser-jsts",
                        "input": data, "output_name": "Operation output"}, "engine_version": "1.0.0",
            "tool_version": "1.0.0", "sources": sources, "geojson": calculate(operation, body, mask)}


def counts(repo):
    with repo.store._connect() as connection:
        return tuple(connection.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
                     for table in ("gis_tasks", "runs", "artifacts", "gis_task_events"))


@pytest.mark.parametrize("operation", ["centroid", "convex_hull", "envelope", "explode", "dissolve", "difference"])
def test_operation_result_cardinality_is_checked_without_recomputing(setup, operation):
    repo, project_id, add, client = setup
    data = payload(operation, add)
    if operation == "difference":
        data["geojson"] = fc()
    data["geojson"]["features"].append(data["geojson"]["features"][0])
    revision = repo.get_project(project_id).revision
    response = client.post(f"/v1/projects/{project_id}/browser-results", json=data)
    assert response.status_code == 422, response.text
    assert counts(repo) == (0, 0, 0, 0)
    assert repo.get_project(project_id).revision == revision


@pytest.mark.parametrize("operation", ["centroid", "convex_hull", "envelope", "explode", "dissolve", "difference"])
def test_new_operation_publication_versions_slots_and_engine(setup, operation, monkeypatch):
    repo, project_id, add, client = setup
    data = payload(operation, add)
    monkeypatch.setattr("app.registry.dispatch", lambda *args, **kwargs: pytest.fail("publication must not dispatch"))
    response = client.post(f"/v1/projects/{project_id}/browser-results", json=data)
    assert response.status_code == 201, response.text
    task = response.json()
    run = repo.store.get_run(task["run_id"])
    assert run.implementation_id == data["request"]["implementation_id"] and run.tool_version == "1.0.0"
    artifact = repo.store.get_artifact(task["artifact_id"])[0]
    execution = artifact["metadata"]["execution"]
    assert execution["implementation_id"] == run.implementation_id
    assert execution["engine_version"] == "1.0.0" and execution["tool_version"] == "1.0.0"
    assert execution["validation"] == "client_computed_structurally_validated"
    assert len(execution["sources"]) == (2 if operation == "difference" else 1)
    assert counts(repo) == (1, 1, 1, 1)


@pytest.mark.parametrize("mutation,status", [
    (lambda p: p["request"].update(implementation_id="browser-jsts"), 409),
    (lambda p: p.update(engine_version="future"), 409),
    (lambda p: p.update(tool_version="2.0.0"), 409),
    (lambda p: p["sources"]["source"].update(layer_id="foreign"), 409),
    (lambda p: p["sources"].update(mask=p["sources"]["source"]), 422),
    (lambda p: p["request"]["input"]["source"].update(id="foreign"), 409),
    (lambda p: p["geojson"]["features"][0]["geometry"]["coordinates"][0][0].append(3), 422),
])
def test_wasm_wrong_binding_version_and_3d_output_write_nothing(setup, mutation, status):
    repo, project_id, add, client = setup
    data = payload("convex_hull", add)
    revision = repo.get_project(project_id).revision
    mutation(data)
    response = client.post(f"/v1/projects/{project_id}/browser-results", json=data)
    assert response.status_code == status, response.text
    assert counts(repo) == (0, 0, 0, 0)
    assert repo.get_project(project_id).revision == revision


@pytest.mark.parametrize("operation", ["centroid", "convex_hull", "envelope", "explode", "dissolve", "difference"])
def test_operation_3d_source_rejected_before_publication(setup, operation):
    repo, project_id, add, client = setup
    data = payload(operation, add)
    body = fc()
    for coordinate in body["features"][0]["geometry"]["coordinates"][0]:
        coordinate.append(3)
    reference, binding = add(body)
    data["request"]["input"]["source"], data["sources"]["source"] = reference, binding
    response = client.post(f"/v1/projects/{project_id}/browser-results", json=data)
    assert response.status_code == 422, response.text
    assert counts(repo) == (0, 0, 0, 0)


@pytest.mark.parametrize("slot", ["source", "mask"])
def test_difference_non_polygon_reference_rejected(setup, slot):
    repo, project_id, add, client = setup
    data = payload("difference", add)
    reference, binding = add(fc("Point", [0, 0]))
    data["request"]["input"][slot], data["sources"][slot] = reference, binding
    response = client.post(f"/v1/projects/{project_id}/browser-results", json=data)
    assert response.status_code == 422, response.text
    assert counts(repo) == (0, 0, 0, 0)


@pytest.mark.parametrize("mutation,status", [
    (lambda p: p["sources"].pop("mask"), 422),
    (lambda p: p["sources"].update(mask=p["sources"]["source"]), 409),
    (lambda p: p["request"].update(implementation_id="browser-geolibre"), 409),
])
def test_difference_requires_correct_mask_slot_and_engine(setup, mutation, status):
    repo, project_id, add, client = setup
    data = payload("difference", add)
    mutation(data)
    response = client.post(f"/v1/projects/{project_id}/browser-results", json=data)
    assert response.status_code == status, response.text
    assert counts(repo) == (0, 0, 0, 0)


@pytest.mark.parametrize("operation", ["convex_hull", "envelope"])
def test_degenerate_global_reference_rejected(setup, operation):
    repo, project_id, add, client = setup
    data = payload(operation, add)
    reference, binding = add(fc("MultiPoint", [[0, 0], [1, 0], [2, 0]]))
    data["request"]["input"]["source"], data["sources"]["source"] = reference, binding
    response = client.post(f"/v1/projects/{project_id}/browser-results", json=data)
    assert response.status_code == 422, response.text
    assert counts(repo) == (0, 0, 0, 0)
