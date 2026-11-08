"""QGIS contracts use synthetic vendor output, never an installed QGIS runtime."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from pyproj import Geod
import pytest
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from app.data import describe_collection
from app.main import app
from app.providers import qgis
from app.registry import ToolError, dispatch
from app.schemas import BufferInput, GeoContext
from app.workspace_models import ProjectCreate, TaskCreate
from app.workspace_store import WorkspaceStore


@pytest.fixture(autouse=True)
def isolated_provider(monkeypatch):
    # Avoid host discovery and cached catalogs leaking between tests.
    monkeypatch.setattr(qgis, "executable", lambda: None)
    monkeypatch.setattr(qgis, "_cache", {})


@pytest.fixture
def source(isolated_store):
    collection = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "school-a", "properties": {"name": "学校 A", "pupils": 120},
         "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]}},
        {"type": "Feature", "id": "school-b", "properties": {"name": "学校 B", "pupils": 80},
         "geometry": {"type": "Point", "coordinates": [114.1744, 22.3193]}},
    ]}
    descriptor = describe_collection("Synthetic schools", collection)
    isolated_store.save_dataset(descriptor, collection)
    return {"kind": "dataset", "id": descriptor.id}, descriptor, collection


def buffer_data(reference, dissolve=False):
    return BufferInput(source=reference, distance=1, unit="km", dissolve=dissolve)


def install_vendor(monkeypatch, mutate=None):
    """Write realistic projected polygons where the vendor is expected to write."""
    monkeypatch.setattr(qgis, "executable", lambda: Path("/synthetic/qgis_process"))
    calls = []

    def invoke(action, algorithm_id=None, inputs=None, timeout=30):
        assert (action, algorithm_id) == ("run", "native:buffer")
        projected = json.loads(Path(inputs["INPUT"]).read_text(encoding="utf-8"))
        polygons = [
            {"type": "Feature",
             "geometry": mapping(shape(feature["geometry"]).buffer(inputs["DISTANCE"], quad_segs=32)),
             "properties": feature["properties"]}
            for feature in projected["features"]
        ]
        if inputs["DISSOLVE"]:
            polygons = [{"type": "Feature",
                         "geometry": mapping(unary_union([shape(f["geometry"]) for f in polygons])),
                         "properties": {}}]
        else:
            # QGIS ordering is not a lineage contract; intentionally reorder.
            polygons.reverse()
        output = {"type": "FeatureCollection", "crs": deepcopy(projected["crs"]), "features": polygons}
        if mutate:
            mutate(output)
        Path(inputs["OUTPUT"]).write_text(json.dumps(output), encoding="utf-8")
        calls.append(deepcopy(inputs))
        return {"qgis_version": "synthetic-4.0.3"}

    monkeypatch.setattr(qgis, "invoke", invoke)
    return calls


def test_unavailable_provider_reports_503_and_no_execution_proof():
    with TestClient(app) as client:
        providers = client.get("/v1/providers").json()["providers"]
        provider = next(p for p in providers if p["id"] == "qgis")
        assert provider["available"] is False
        assert provider["catalog_is_execution_proof"] is False
        assert client.get(provider["catalog_path"]).status_code == 503
        assert client.get("/v1/providers/qgis/algorithms/native:buffer").status_code == 503
        implementation = next(i for i in client.get("/v1/implementations").json()["implementations"]
                              if i["id"] == "qgis")
        assert implementation["available"] is False


def test_catalog_metadata_does_not_register_new_executable_tools(monkeypatch):
    monkeypatch.setattr(qgis, "executable", lambda: Path("/synthetic/qgis_process"))
    calls = []

    def invoke(action, identifier=None):
        calls.append((action, identifier))
        if action == "help":
            return {"id": identifier, "parameters": {"INPUT": {"type": "source"}}}
        return {"qgis_version": "synthetic-4.0.3", "providers": {"native": {"algorithms": {
            "native:buffer": {"name": "Buffer"},
            "native:arbitrary": {"name": "Unvalidated catalog tool", "execution_status": "validated"},
        }}}}

    monkeypatch.setattr(qgis, "invoke", invoke)
    with TestClient(app) as client:
        before = client.get("/v1/tools").json()
        catalog = client.get("/v1/providers/qgis/algorithms").json()
        assert catalog["count"] == 2
        assert catalog["version"] == "synthetic-4.0.3"
        assert {a["execution_status"] for a in catalog["algorithms"]} == {"catalog_only"}
        assert client.get("/v1/providers/qgis/algorithms/native:buffer").status_code == 200
        assert client.get("/v1/providers/qgis/algorithms/native:missing").status_code == 404
        assert client.get("/v1/tools").json() == before
    assert calls == [("list", None), ("help", "native:buffer")]


@pytest.mark.parametrize("action,identifier", [
    ("help", "native:buffer & calc.exe"), ("run", "native:buffer;touch /tmp/owned"),
    ("run", "../native:buffer"), ("run", "native:buffer\ncalc.exe"),
    ("run", "native:buffer%PATH%"), ("run", "native:buffer|whoami"),
    ("list", "native:buffer & calc.exe"), ("invalid", "native:buffer"),
])
def test_invalid_operations_never_launch_process(monkeypatch, action, identifier):
    monkeypatch.setattr(qgis, "executable", lambda: Path("/synthetic/qgis_process"))

    def forbidden(*args, **kwargs):
        pytest.fail("invalid operation must not reach subprocess")

    monkeypatch.setattr(qgis.subprocess, "run", forbidden)
    with pytest.raises(ToolError) as error:
        qgis.invoke(action, identifier)
    assert error.value.status_code == 422


@pytest.mark.parametrize("unsafe_path", [
    r"E:\QGIS & calc\qgis.bat", r"E:\QGIS\qgis%PATH%.bat",
])
def test_windows_bridge_rejects_unsafe_executable_paths(monkeypatch, unsafe_path):
    monkeypatch.setattr(qgis, "executable", lambda: Path("/mnt/e/QGIS/bin/qgis.bat"))
    monkeypatch.setattr(qgis, "external_path", lambda *args: unsafe_path)
    monkeypatch.setattr(qgis.subprocess, "run", lambda *args, **kwargs: pytest.fail("must reject before launch"))
    with pytest.raises(ToolError) as error:
        qgis.invoke("run", "native:buffer", {"INPUT": "synthetic"})
    assert error.value.status_code == 503


def test_windows_bridge_quotes_installation_paths_with_spaces(monkeypatch):
    from types import SimpleNamespace
    captured=[]
    monkeypatch.setattr(qgis,'executable',lambda:Path('/mnt/c/Program Files/QGIS/bin/qgis_process-qgis.bat'))
    monkeypatch.setattr(qgis,'external_path',lambda *args:r'C:\Program Files\QGIS\bin\qgis_process-qgis.bat')
    def run(argv,**kwargs):
        captured.append(argv)
        return SimpleNamespace(returncode=0,stdout='{"providers":{}}')
    monkeypatch.setattr(qgis.subprocess,'run',run)
    assert qgis.invoke('list')=={'providers':{}}
    assert captured[0][-1].startswith('"C:\\Program Files\\QGIS\\bin\\qgis_process-qgis.bat" ')


@pytest.mark.parametrize("bridge", [False, True])
def test_resource_paths_are_passed_as_json_stdin(monkeypatch, bridge):
    executable = Path("/mnt/e/QGIS/bin/qgis.bat") if bridge else Path("/synthetic/qgis_process")
    monkeypatch.setattr(qgis, "executable", lambda: executable)
    monkeypatch.setattr(qgis, "external_path", lambda *args: r"E:\QGIS\bin\qgis.bat")
    inputs = {"INPUT": "学校 & %PATH% | calc.exe.geojson", "OUTPUT": "out ; .geojson",
              "DISTANCE": 1000, "DISSOLVE": False}
    captured = []

    def run(argv, **kwargs):
        captured.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout=json.dumps({"qgis_version": "synthetic"}))

    monkeypatch.setattr(qgis.subprocess, "run", run)
    assert qgis.invoke("run", "native:buffer", inputs)["qgis_version"] == "synthetic"
    argv, kwargs = captured[0]
    assert isinstance(argv, list)
    assert not kwargs.get("shell", False)
    assert json.loads(kwargs["input"]) == {"inputs": inputs}
    assert all(value not in str(argv) for value in (inputs["INPUT"], inputs["OUTPUT"]))
    assert kwargs["env"]["QT_QPA_PLATFORM"] == "offscreen"


@pytest.mark.parametrize("implementation,available,input_kind,status,message", [
    ("unknown", True, "point", 422, "not registered"),
    ("qgis", False, "point", 503, "unavailable"),
    ("qgis", True, "point", 422, "requires a source layer"),
    ("qgis", True, "other-tool", 422, "not registered"),
])
def test_failed_implementation_selection_creates_no_task(
        isolated_store, monkeypatch, implementation, available, input_kind, status, message):
    monkeypatch.setattr(qgis, "executable", lambda: Path("/synthetic/qgis_process") if available else None)
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name="Synthetic project"))
    request = TaskCreate(request_key="test-selection", implementation_id=implementation,
                         tool_id="data.describe" if input_kind == "other-tool" else "vector.buffer",
                         input={"dataset_id": "synthetic"} if input_kind == "other-tool" else
                         {"coordinate": [114.1694, 22.3193], "distance": 1000})
    with pytest.raises(ToolError, match=message) as error:
        repo.create_task(project.id, request)
    assert error.value.status_code == status
    assert repo.list_tasks(project.id) == []
    assert repo.get_project(project.id) == project
    assert isolated_store.list_runs() == []
    with isolated_store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM gis_task_events").fetchone()[0] == 0


@pytest.mark.parametrize("implementation", [None, "python"])
def test_default_and_explicit_python_work_without_qgis(isolated_store, implementation):
    record = dispatch("vector.buffer", {"coordinate": [114.1694, 22.3193], "distance": 1000},
                      isolated_store, GeoContext(), implementation_id=implementation)
    assert record.status == "succeeded"
    assert record.implementation_id == "python"
    artifact = isolated_store.get_artifact(record.artifact_id)[0]
    assert artifact["geometry"]["type"] == "Polygon"
    assert artifact["metadata"]["implementation_id"] == "python"


def test_qgis_source_required_even_when_called_directly(isolated_store):
    with pytest.raises(ToolError, match="requires a source layer"):
        qgis.metric_buffer(BufferInput(coordinate=[114.1694, 22.3193], distance=1000), isolated_store)


@pytest.mark.parametrize("dissolve", [False, True])
def test_metric_buffer_preserves_wgs84_semantics_and_source_lineage(
        isolated_store, source, monkeypatch, dissolve):
    reference, descriptor, collection = source
    calls = install_vendor(monkeypatch)
    record = dispatch("vector.buffer", buffer_data(reference, dissolve).model_dump(mode="json"),
                      isolated_store, GeoContext(), implementation_id="qgis")
    assert record.status == "succeeded" and record.implementation_id == "qgis"
    artifact = isolated_store.get_artifact(record.artifact_id)[0]
    metadata = artifact["metadata"]
    assert metadata["source_crs"] == metadata["output_crs"] == "EPSG:4326"
    assert metadata["calculation_crs"] == "EPSG:32650"
    assert metadata["source_count"] == 2 and metadata["distance_m"] == 1000
    assert metadata["engine_version"] == "synthetic-4.0.3"
    assert record.sources == [{"kind": "dataset", "id": descriptor.id, "version": descriptor.version}]
    assert len(artifact["features"]) == (1 if dissolve else 2)
    assert calls[0]["DISTANCE"] == 1000 and calls[0]["DISSOLVE"] is dissolve
    assert not Path(calls[0]["INPUT"]).exists() and not Path(calls[0]["OUTPUT"]).exists()
    if dissolve:
        assert artifact["features"][0]["properties"] is None
        assert artifact["features"][0]["provenance"] == {"source_indices": [0, 1]}
    else:
        geod = Geod(ellps="WGS84")
        for index, feature in enumerate(artifact["features"]):
            original = collection["features"][index]
            assert feature["id"] == original["id"]
            assert feature["properties"] == original["properties"]
            assert feature["provenance"] == {"source_index": index, "source_id": original["id"]}
            lon, lat = original["geometry"]["coordinates"]
            for x, y in feature["geometry"]["coordinates"][0][::16]:
                _, _, distance = geod.inv(lon, lat, x, y)
                assert abs(distance - 1000) < 2


@pytest.mark.parametrize("failure,message", [
    ("wrong-crs", "CRS does not match"),
    ("missing-crs", "CRS does not match"),
    ("missing-feature", "cardinality"),
    ("extra-feature", "cardinality"),
    ("duplicate-index", "source lineage"),
    ("missing-index", "source lineage"),
    ("boolean-index", "source lineage"),
    ("out-of-range-index", "source lineage"),
    ("non-polygon", "valid polygon"),
    ("invalid-polygon", "valid polygon"),
])
def test_invalid_vendor_output_cannot_publish_artifact(isolated_store, source, monkeypatch, failure, message):
    reference, _, _ = source

    def mutate(output):
        if failure == "wrong-crs":
            output["crs"]["properties"]["name"] = "EPSG:4326"
        elif failure == "missing-crs":
            output.pop("crs")
        elif failure == "missing-feature":
            output["features"].pop()
        elif failure == "extra-feature":
            output["features"].append(deepcopy(output["features"][0]))
        elif failure == "duplicate-index":
            output["features"][1]["properties"] = deepcopy(output["features"][0]["properties"])
        elif failure == "missing-index":
            output["features"][0]["properties"] = {}
        elif failure == "boolean-index":
            output["features"][0]["properties"]["gs_source_index"] = True
        elif failure == "out-of-range-index":
            output["features"][0]["properties"]["gs_source_index"] = 99
        elif failure == "non-polygon":
            output["features"][0]["geometry"] = {"type": "Point", "coordinates": [200000, 2500000]}
        elif failure == "invalid-polygon":
            output["features"][0]["geometry"] = {"type": "Polygon", "coordinates": [
                [[200000, 2500000], [200100, 2500100], [200000, 2500100],
                 [200100, 2500000], [200000, 2500000]]]}

    install_vendor(monkeypatch, mutate)
    with pytest.raises(ToolError, match=message) as error:
        dispatch("vector.buffer", buffer_data(reference).model_dump(mode="json"),
                 isolated_store, GeoContext(), implementation_id="qgis")
    assert error.value.status_code == 502
    assert isolated_store.list_runs() == []
    with isolated_store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0


def test_dissolve_rejects_multiple_vendor_features(isolated_store, source, monkeypatch):
    def mutate(output):
        output["features"].append(deepcopy(output["features"][0]))

    install_vendor(monkeypatch, mutate)
    with pytest.raises(ToolError, match="cardinality"):
        qgis.metric_buffer(buffer_data(source[0], dissolve=True), isolated_store)


@pytest.mark.parametrize("first_implementation,retry_implementation", [(None, "python"), ("python", None)])
def test_default_and_python_retries_share_one_task(
        isolated_store, first_implementation, retry_implementation):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name="Idempotent project"))
    payload = {"request_key": "same-key", "tool_id": "vector.buffer",
               "input": {"coordinate": [114.1694, 22.3193], "distance": 1000}}
    first = repo.create_task(project.id, TaskCreate(**payload, implementation_id=first_implementation))
    retry = repo.create_task(project.id, TaskCreate(**payload, implementation_id=retry_implementation))
    assert retry == first
    assert len(repo.list_tasks(project.id)) == 1
    assert len(repo.task_events(project.id, first.id)) == 1
    with pytest.raises(ToolError, match="different input") as error:
        repo.create_task(project.id, TaskCreate(**payload, implementation_id="qgis"))
    assert error.value.status_code == 409
    assert repo.list_tasks(project.id) == [first]


@pytest.mark.parametrize("retry_implementation", [None, "python"])
def test_pre_upgrade_task_hash_can_be_replayed(isolated_store, retry_implementation):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name="Pre-upgrade project"))
    request = TaskCreate(request_key="old-key", tool_id="vector.buffer",
                         input={"coordinate": [114.1694, 22.3193], "distance": 1000})
    original = repo.create_task(project.id, request)
    # Simulate a database written before implementation_id existed in TaskCreate.
    legacy_request = request.model_dump(mode="json", exclude={"request_key", "implementation_id"})
    legacy_hash = hashlib.sha256(json.dumps(legacy_request, sort_keys=True, ensure_ascii=False,
                                            separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    legacy_record = original.model_dump(mode="json")
    legacy_record["request"].pop("implementation_id")
    with isolated_store._connect() as connection:
        connection.execute("UPDATE gis_tasks SET request_hash=?,record=? WHERE id=?",
                           (legacy_hash, json.dumps(legacy_record), original.id))
    retry = repo.create_task(project.id, request.model_copy(update={"implementation_id": retry_implementation}))
    assert retry == original
    assert len(repo.list_tasks(project.id)) == 1
    assert len(repo.task_events(project.id, original.id)) == 1


@pytest.mark.parametrize("action,identifier", [("list", None), ("help", "native:buffer")])
def test_inputs_are_rejected_for_non_execution_operations(monkeypatch, action, identifier):
    monkeypatch.setattr(qgis, "executable", lambda: Path("/synthetic/qgis_process"))
    monkeypatch.setattr(qgis.subprocess, "run", lambda *args, **kwargs: pytest.fail("must reject before launch"))
    with pytest.raises(ToolError) as error:
        qgis.invoke(action, identifier, {"INPUT": "synthetic"})
    assert error.value.status_code == 422


def test_vendor_failure_does_not_expose_private_diagnostics(monkeypatch):
    monkeypatch.setattr(qgis, "executable", lambda: Path("/synthetic/qgis_process"))
    monkeypatch.setattr(qgis.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(
        returncode=1, stdout="private path /home/user/secret", stderr="credential=private-value"))
    with pytest.raises(ToolError) as error:
        qgis.invoke("run", "native:buffer", {"INPUT": "synthetic"})
    assert error.value.status_code == 422
    assert "private" not in str(error.value) and "credential" not in str(error.value)
