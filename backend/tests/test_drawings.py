"""Drawing resources preserve identities and commit with project/receipt atomically."""

from copy import deepcopy
from datetime import datetime
import json
import sqlite3
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app import workspace_api
from app.main import app
from app.registry import dispatch
from app.store import Store
from app.workspace_models import ProjectCreate
from app.workspace_store import TaskOutputStore, WorkspaceStore


@pytest.fixture
def repo(isolated_store):
    return WorkspaceStore(isolated_store)


@pytest.fixture
def api(monkeypatch, repo):
    # Request validation/publication tests must not race a background worker.
    monkeypatch.setattr(workspace_api, "runner_for", lambda store: SimpleNamespace(repository=repo))
    with TestClient(app) as client:
        yield client


@pytest.fixture
def project(repo):
    return repo.create_project(ProjectCreate(name="Synthetic drawing project"))


def drawing_payload(key="drawing-1"):
    return {"request_key": key, "name": "学校、道路与用地",
            "style": {"color": "#123456", "opacity": .6, "width": 2},
            "geojson": {"type": "FeatureCollection", "features": [
                {"type": "Feature", "id": 0, "properties": {"name": "学校 A", "id": "property-a"},
                 "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]}},
                {"type": "Feature", "id": "road-b", "properties": {"name": "道路 B", "length": 200},
                 "geometry": {"type": "LineString", "coordinates": [[114.17, 22.32], [114.174, 22.321]]}},
                {"type": "Feature", "id": "parcel-c", "properties": {"name": "用地 C", "public": True},
                 "geometry": {"type": "Polygon", "coordinates": [[
                     [114.175, 22.32], [114.179, 22.32], [114.179, 22.324],
                     [114.175, 22.324], [114.175, 22.32]]]}},
            ]}}


def receipt_count(repo):
    with repo.store._connect() as connection:
        return connection.execute("SELECT COUNT(*) FROM gis_drawings").fetchone()[0]


def assert_no_drawing_writes(repo, project):
    assert repo.get_project(project.id) == project
    assert repo.store.list_datasets() == []
    assert repo.store.list_runs() == []
    assert receipt_count(repo) == 0


def post_drawing(api, project_id, payload):
    return api.post("/v1/projects/" + project_id + "/drawings", json=payload)


def test_point_line_polygon_preserve_chinese_attributes_ids_style_and_origin(api, repo, project):
    payload = drawing_payload()
    response = post_drawing(api, project.id, payload)
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["project_id"] == project.id
    descriptor, collection = repo.store.get_dataset(receipt["resource"]["id"])
    assert receipt["resource"] == {"kind": "dataset", "id": descriptor.id, "version": descriptor.version}
    assert descriptor.feature_count == 3
    assert descriptor.geometry_types == ["LineString", "Point", "Polygon"]
    assert collection["features"] == payload["geojson"]["features"]
    origin = descriptor.provenance
    assert origin["kind"] == "map_drawing" and origin["project_id"] == project.id
    assert origin["source_crs"] == "EPSG:4326"
    assert datetime.fromisoformat(origin["created_at"]).tzinfo is not None
    assert collection["metadata"]["origin"] == origin
    assert receipt["descriptor"] == descriptor.model_dump(mode="json")

    current = repo.get_project(project.id)
    assert current.revision == project.revision + 1 and len(current.layers) == 1
    layer = current.layers[0]
    assert layer.id == receipt["layer_id"] and layer.resource.model_dump() == receipt["resource"]
    assert layer.name == payload["name"] and layer.visible is True
    assert layer.style.color == "#123456" and layer.style.opacity == .6 and layer.style.width == 2
    content = api.get(f"/v1/projects/{project.id}/layers/{layer.id}/content")
    assert content.status_code == 200
    assert content.json()["geojson"] == collection and content.json()["descriptor"] == receipt["descriptor"]
    context = api.get(f"/v1/projects/{project.id}/context").json()
    assert context["layers"][0]["resource"] == receipt["resource"]
    assert context["layers"][0]["descriptor"]["provenance"] == origin
    assert "geojson" not in context["layers"][0] and "features" not in context["layers"][0]["descriptor"]
    assert receipt_count(repo) == 1


def test_drawing_is_a_real_buffer_task_source_with_versioned_origin(api, repo, project):
    receipt = post_drawing(api, project.id, drawing_payload()).json()
    source = {"kind": "dataset", "id": receipt["resource"]["id"]}
    response = api.post(f"/v1/projects/{project.id}/tasks", json={
        "request_key": "buffer-drawing", "tool_id": "vector.buffer", "output_name": "Drawn feature buffers",
        "input": {"source": source, "distance": 100, "unit": "m", "dissolve": False},
    })
    assert response.status_code == 202, response.text
    task, token = repo.claim_task()
    assert task.id == response.json()["id"]
    sink = TaskOutputStore(repo, project.id, task.id, token)
    record = dispatch(task.request.tool_id, task.request.input, sink,
                      task.request.context, persist_failure=True)
    assert record.status == "succeeded"
    expected_source = {**source, "version": receipt["resource"]["version"],
                       "origin": receipt["descriptor"]["provenance"]}
    assert record.sources == [expected_source]
    artifact = repo.store.get_artifact(record.artifact_id)[0]
    assert artifact["metadata"]["sources"] == [expected_source]
    assert len(artifact["features"]) == 3
    assert [f["id"] for f in artifact["features"]] == [0, "road-b", "parcel-c"]
    assert [f["properties"] for f in artifact["features"]] == [
        f["properties"] for f in drawing_payload()["geojson"]["features"]]
    completed = repo.get_task(project.id, task.id)
    assert completed.status == "succeeded" and completed.artifact_id == record.artifact_id
    assert completed.output_layer_id is not None
    assert len(repo.get_project(project.id).layers) == 2


def test_same_request_replay_survives_restart_and_layer_deletion_without_recreating_it(api, repo, project):
    payload = drawing_payload()
    first = post_drawing(api, project.id, payload).json()
    saved_project = repo.get_project(project.id)
    replay = post_drawing(api, project.id, deepcopy(payload))
    assert replay.status_code == 201 and replay.json() == first
    assert repo.get_project(project.id) == saved_project
    assert len(repo.store.list_datasets()) == 1 and receipt_count(repo) == 1
    restarted = WorkspaceStore(Store(repo.store.path, recover_workflows=False))
    assert restarted.get_project(project.id) == saved_project
    from app.workspace_models import DrawingCreate
    assert restarted.save_drawing(project.id, DrawingCreate.model_validate(payload)) == first
    layer_id = first["layer_id"]
    deleted = api.delete(f"/v1/projects/{project.id}/layers/{layer_id}?revision={saved_project.revision}")
    assert deleted.status_code == 200
    after_delete = repo.get_project(project.id)
    assert after_delete.layers == []
    replay = post_drawing(api, project.id, payload)
    assert replay.status_code == 201 and replay.json() == first
    assert repo.get_project(project.id) == after_delete
    assert len(repo.store.list_datasets()) == 1 and receipt_count(repo) == 1


@pytest.mark.parametrize("change", ["name", "coordinate", "style"])
def test_request_key_conflict_does_not_mutate_prior_resource(api, repo, project, change):
    payload = drawing_payload()
    receipt = post_drawing(api, project.id, payload).json()
    saved_project = repo.get_project(project.id)
    saved_dataset = repo.store.get_dataset(receipt["resource"]["id"])
    changed = deepcopy(payload)
    if change == "name":
        changed["name"] = "Different name"
    elif change == "coordinate":
        changed["geojson"]["features"][0]["geometry"]["coordinates"][0] += .001
    else:
        changed["style"]["opacity"] = .3
    response = post_drawing(api, project.id, changed)
    assert response.status_code == 409
    assert repo.get_project(project.id) == saved_project
    assert repo.store.get_dataset(receipt["resource"]["id"]) == saved_dataset
    assert len(repo.store.list_datasets()) == 1 and receipt_count(repo) == 1


def test_same_request_key_is_scoped_to_each_project(api, repo, project):
    other = repo.create_project(ProjectCreate(name="Other project"))
    first = post_drawing(api, project.id, drawing_payload()).json()
    second = post_drawing(api, other.id, drawing_payload()).json()
    assert first["resource"]["id"] != second["resource"]["id"]
    assert first["descriptor"]["provenance"]["project_id"] == project.id
    assert second["descriptor"]["provenance"]["project_id"] == other.id
    assert receipt_count(repo) == 2


@pytest.mark.parametrize("case", [
    "empty", "self-intersection", "missing-geometry", "null-geometry", "non-object-geometry",
    "non-object-feature", "missing-properties", "point-empty", "short-line", "open-ring",
    "boolean-position", "string-position", "out-of-range-position", "outside-crs",
    "unsupported-multi", "metadata-not-object", "boolean-id", "empty-name",
])
def test_invalid_drawing_geometry_and_contract_have_no_writes(api, repo, project, case):
    payload = drawing_payload()
    collection = payload["geojson"]
    feature = collection["features"][0]
    if case == "empty":
        collection["features"] = []
    elif case == "self-intersection":
        feature["geometry"] = {"type": "Polygon", "coordinates": [[
            [114, 22], [114.1, 22.1], [114, 22.1], [114.1, 22], [114, 22]]]}
    elif case == "missing-geometry":
        feature.pop("geometry")
    elif case == "null-geometry":
        feature["geometry"] = None
    elif case == "non-object-geometry":
        feature["geometry"] = "Point"
    elif case == "non-object-feature":
        collection["features"][0] = None
    elif case == "missing-properties":
        feature.pop("properties")
    elif case == "point-empty":
        feature["geometry"]["coordinates"] = []
    elif case == "short-line":
        feature["geometry"] = {"type": "LineString", "coordinates": [[114, 22]]}
    elif case == "open-ring":
        feature["geometry"] = {"type": "Polygon", "coordinates": [[[114, 22], [114.1, 22], [114.1, 22.1], [114, 22.1]]]}
    elif case == "boolean-position":
        feature["geometry"]["coordinates"][0] = True
    elif case == "string-position":
        feature["geometry"]["coordinates"][0] = "114"
    elif case == "out-of-range-position":
        feature["geometry"]["coordinates"][0] = 181
    elif case == "outside-crs":
        collection["crs"] = {"type": "name", "properties": {"name": "EPSG:3857"}}
    elif case == "unsupported-multi":
        feature["geometry"] = {"type": "MultiPoint", "coordinates": [[114, 22]]}
    elif case == "metadata-not-object":
        collection["metadata"] = "bad"
    elif case == "boolean-id":
        feature["id"] = True
    elif case == "empty-name":
        payload["name"] = "   "
    response = post_drawing(api, project.id, payload)
    assert response.status_code == 422, response.text
    assert_no_drawing_writes(repo, project)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 2**53])
def test_nonfinite_and_unsafe_numeric_json_is_rejected_before_writes(api, repo, project, value):
    payload = drawing_payload()
    payload["geojson"]["features"][0]["properties"]["unsafe"] = value
    response = api.post(f"/v1/projects/{project.id}/drawings", content=json.dumps(payload),
                        headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert_no_drawing_writes(repo, project)


@pytest.mark.parametrize("size,status", [(1000, 201), (1001, 422)])
def test_feature_limit_accepts_boundary_and_rejects_overflow(api, repo, project, size, status):
    payload = drawing_payload()
    point = payload["geojson"]["features"][0]
    payload["geojson"]["features"] = [{**deepcopy(point), "id": i} for i in range(size)]
    response = post_drawing(api, project.id, payload)
    assert response.status_code == status, response.text
    if status == 201:
        assert response.json()["descriptor"]["feature_count"] == 1000
        assert len(repo.get_project(project.id).layers) == 1
    else:
        assert_no_drawing_writes(repo, project)


def test_request_byte_limit_rejects_before_storage(api, repo, project):
    payload = drawing_payload()
    payload["geojson"]["features"][0]["properties"]["huge"] = "x" * (1024 * 1024)
    response = post_drawing(api, project.id, payload)
    assert response.status_code == 413
    assert_no_drawing_writes(repo, project)


def test_missing_project_returns_404_without_resources(api, repo, project):
    response = post_drawing(api, "not-a-project", drawing_payload())
    assert response.status_code == 404
    assert_no_drawing_writes(repo, project)


@pytest.mark.parametrize("boundary", ["dataset", "project", "receipt"])
def test_drawing_transaction_rolls_back_each_storage_boundary_and_can_retry(
        api, repo, project, monkeypatch, boundary):
    with monkeypatch.context() as patch:
        if boundary == "dataset":
            original = repo.store._save_dataset_in

            def failed(connection, descriptor, collection):
                original(connection, descriptor, collection)
                raise sqlite3.OperationalError("private drawing dataset failure")

            patch.setattr(repo.store, "_save_dataset_in", failed)
        elif boundary == "project":
            original = repo._save_project

            def failed(connection, current):
                original(connection, current)
                raise sqlite3.OperationalError("private drawing project failure")

            patch.setattr(repo, "_save_project", failed)
        else:
            with repo.store._connect() as connection:
                message = chr(39) + "private drawing receipt failure" + chr(39)
                connection.execute("CREATE TRIGGER fail_drawing AFTER INSERT ON gis_drawings "
                                   "BEGIN SELECT RAISE(ABORT, " + message + "); END")
        response = post_drawing(api, project.id, drawing_payload())
        assert response.status_code == 503, response.text
        assert "private" not in response.text
        assert_no_drawing_writes(repo, project)
    if boundary == "receipt":
        with repo.store._connect() as connection:
            connection.execute("DROP TRIGGER fail_drawing")
    retry = post_drawing(api, project.id, drawing_payload())
    assert retry.status_code == 201, retry.text
    assert len(repo.store.list_datasets()) == 1 and receipt_count(repo) == 1
    assert repo.get_project(project.id).revision == project.revision + 1



def test_eight_concurrent_replays_commit_only_one_dataset_layer_and_receipt(repo, project):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from app.workspace_models import DrawingCreate

    request = DrawingCreate.model_validate(drawing_payload())
    ready = threading.Barrier(8)

    def save():
        ready.wait(timeout=10)
        return repo.save_drawing(project.id, request)

    with ThreadPoolExecutor(max_workers=8) as pool:
        receipts = list(pool.map(lambda _: save(), range(8)))
    assert all(receipt == receipts[0] for receipt in receipts)
    current = repo.get_project(project.id)
    assert current.revision == project.revision + 1
    assert len(current.layers) == 1
    assert current.layers[0].id == receipts[0]["layer_id"]
    assert len(repo.store.list_datasets()) == 1 and receipt_count(repo) == 1


def test_concurrent_distinct_drawings_cannot_exceed_project_layer_limit(repo, project):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from app.registry import ToolError
    from app.workspace_models import DrawingCreate, LayerCreate, ResourceRef

    base = repo.save_drawing(project.id, DrawingCreate.model_validate(drawing_payload("base-layer")))
    reference = ResourceRef.model_validate(base["resource"])
    for index in range(98):
        repo.add_layer(project.id, LayerCreate(name="Existing " + str(index), resource=reference))
    before = repo.get_project(project.id)
    assert len(before.layers) == 99
    ready = threading.Barrier(2)

    def save(key):
        ready.wait(timeout=10)
        try:
            receipt = repo.save_drawing(project.id, DrawingCreate.model_validate(drawing_payload(key)))
            return key, receipt, None
        except ToolError as error:
            return key, None, error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(save, ["last-slot-a", "last-slot-b"]))
    successes = [(key, receipt) for key, receipt, status in outcomes if status is None]
    failures = [(key, status) for key, receipt, status in outcomes if receipt is None]
    assert len(successes) == 1 and len(failures) == 1
    assert failures[0][1] == 413
    after = repo.get_project(project.id)
    assert len(after.layers) == 100 and after.revision == before.revision + 1
    assert len(repo.store.list_datasets()) == 2 and receipt_count(repo) == 2
    with repo.store._connect() as connection:
        keys = {row[0] for row in connection.execute(
            "SELECT request_key FROM gis_drawings WHERE project_id=?", (project.id,))}
    assert keys == {"base-layer", successes[0][0]}
    assert {layer.resource.id for layer in after.layers} == {
        base["resource"]["id"], successes[0][1]["resource"]["id"]}


@pytest.mark.parametrize("geometry", [
    {"type": "LineString", "coordinates": [[179.9, 10], [-179.9, 10]]},
    {"type": "Polygon", "coordinates": [[
        [179.9, 10], [-179.9, 10], [-179.9, 11], [179.9, 11], [179.9, 10]]]},
])
def test_contiguous_edges_crossing_antimeridian_require_split_and_write_nothing(
        api, repo, project, geometry):
    payload = drawing_payload()
    payload["geojson"]["features"] = [
        {"type": "Feature", "id": "crossing", "properties": {"name": "Needs split"},
         "geometry": geometry}]
    response = post_drawing(api, project.id, payload)
    assert response.status_code == 422
    assert "antimeridian" in response.text.lower() and "split" in response.text.lower()
    assert_no_drawing_writes(repo, project)


def test_independent_globally_separated_points_are_not_rejected_as_crossing_edges(api, repo, project):
    payload = drawing_payload()
    payload["geojson"]["features"] = [
        {"type": "Feature", "id": "east", "properties": {"name": "East side"},
         "geometry": {"type": "Point", "coordinates": [179.9, 10]}},
        {"type": "Feature", "id": "west", "properties": {"name": "West side"},
         "geometry": {"type": "Point", "coordinates": [-179.9, -10]}},
    ]
    response = post_drawing(api, project.id, payload)
    assert response.status_code == 201, response.text
    _, collection = repo.store.get_dataset(response.json()["resource"]["id"])
    assert collection["features"] == payload["geojson"]["features"]
    assert len(repo.get_project(project.id).layers) == 1
    assert len(repo.store.list_datasets()) == 1 and receipt_count(repo) == 1
