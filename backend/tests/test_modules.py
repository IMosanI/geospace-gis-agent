"""Controlled module contracts, lifecycle and compiler/decision integration."""
import json
import os
import subprocess
import sys
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app import main, registry
from app.data import describe_collection
from app.main import app
from app.modules import ModuleDefinition, ModuleManager
from app.registry import Registration, SourceState, resolve_source
from app.schemas import DataRef, GeoModuleSpec, GeoToolSpec, StrictModel

client = TestClient(app)


class EchoInput(StrictModel):
    right: DataRef


def echo(data, store):
    _, collection, provenance = resolve_source(store, data.right)
    return dict(collection), [provenance]


def echo_definition(module_id="test.echo", tool_id="test.echo", dependencies=()):
    spec = GeoToolSpec(id=tool_id, name="Reference echo", description="Test-only vector passthrough",
                       input_schema=EchoInput.model_json_schema(), version="1.0.0",
                       output_kind="FeatureCollection")
    registration = Registration(spec, EchoInput, echo, ("right",),
                                lambda data, sources: sources["right"],
                                lambda primary, secondary: primary is not None)
    manifest = GeoModuleSpec(id=module_id, name="Echo fixture", version="1.0.0", description="Test-only",
                             tool_ids=[tool_id], dependencies=list(dependencies))
    return ModuleDefinition(manifest, (registration,))


@pytest.fixture
def installed_module():
    # Use the actual dispatcher catalog, but restore it even after an assertion fails.
    catalog, inputs = dict(registry._REGISTRY), dict(registry.INPUT_MODELS)
    manager = ModuleManager()
    definition = echo_definition()
    manager.register(definition)
    manager.enable(definition.manifest.id)
    yield manager
    registry._REGISTRY.clear()
    registry._REGISTRY.update(catalog)
    registry.INPUT_MODELS.clear()
    registry.INPUT_MODELS.update(inputs)


def upload(kind="Point"):
    coordinates = [114.17, 22.32] if kind == "Point" else [[[114,22],[115,22],[115,23],[114,23],[114,22]]]
    collection = {"type":"FeatureCollection", "features":[{"type":"Feature", "id":"source-id",
                  "properties":{"count":7}, "geometry":{"type":kind,"coordinates":coordinates}}]}
    response = client.post("/v1/datasets", json={"name":"W4 synthetic fixture","geojson":collection})
    assert response.status_code == 201
    return {"kind":"dataset", "id":response.json()["id"]}


def graph(nodes):
    return {"schema_version":"1.0.0", "name":"W4 module fixture", "nodes":nodes}


def test_builtin_module_catalog_and_no_http_lifecycle_mutation():
    modules = client.get("/v1/modules").json()["modules"]
    assert {item["id"] for item in modules} == {"vector.analysis", "vector.operations", "data.catalog", "raster.analysis", "insar.analysis", "map.cartography", "terrain.analysis", "spectral.analysis", "qgis.processing", "data.postgis", "python.gis", "earthengine.cloud"}
    assert all(item["enabled"] for item in modules)
    assert {tool for item in modules for tool in item["tool_ids"]} == {tool["id"] for tool in client.get("/v1/tools").json()["tools"]}
    assert client.post("/v1/modules", json={"id":"data.catalog","enabled":False}).status_code == 405


@pytest.mark.parametrize("id", ["unsupported", "sources", "workflow", "toolbox", "Test.echo", "test echo", " test.echo"])
def test_invalid_or_reserved_tool_ids_leave_no_partial_registration(id):
    manager = ModuleManager({}, {})
    with pytest.raises(ValueError):
        manager.register(echo_definition(tool_id=id))
    assert not manager.catalog and not manager.definitions and not manager.input_models


def test_atomic_multi_tool_registration_failure():
    manager = ModuleManager({}, {})
    definition = echo_definition()
    bad = replace(definition.registrations[0], spec=definition.registrations[0].spec.model_copy(update={"id":"test.bad"}), handler=None)
    manifest = definition.manifest.model_copy(update={"tool_ids":["test.echo","test.bad"]})
    with pytest.raises(ValueError, match="handler"):
        manager.register(ModuleDefinition(manifest, (*definition.registrations, bad)))
    assert not manager.definitions and not manager.catalog


def test_duplicate_ids_are_owned_even_when_module_is_disabled():
    manager = ModuleManager({}, {})
    definition = echo_definition()
    manager.register(definition)
    with pytest.raises(ValueError, match="module is already"):
        manager.register(definition)
    with pytest.raises(ValueError, match="owned"):
        manager.register(echo_definition(module_id="test.other"))
    with pytest.raises(ValueError, match="unique"):
        manager.register(ModuleDefinition(definition.manifest.model_copy(update={"id":"test.duplicate","tool_ids":["test.echo","test.echo"]}), definition.registrations * 2))
    assert list(manager.definitions) == ["test.echo"]


def test_enable_disable_inputs_and_immutable_manifest_snapshot():
    manager = ModuleManager({}, {})
    definition = echo_definition()
    manager.register(definition)
    definition.manifest.tool_ids.clear()
    definition.registrations[0].spec.id = "test.changed"
    manager.enable("test.echo")
    manager.enable("test.echo")
    assert manager.catalog["test.echo"].spec.module_id == "test.echo"
    assert manager.input_models["test.echo"] is EchoInput
    visible = manager.list_modules()
    visible[0].tool_ids.clear()
    assert manager.list_modules()[0].tool_ids == ["test.echo"]
    manager.disable("test.echo")
    manager.disable("test.echo")
    assert not manager.catalog and not manager.input_models
    manager.enable("test.echo")
    assert manager.catalog["test.echo"].spec.version == "1.0.0"


def test_dependency_order_cycle_and_disable_protection():
    manager = ModuleManager({}, {})
    manager.register(echo_definition("test.child", "test.child", ["test.parent"]))
    with pytest.raises(ValueError, match="enabled first"):
        manager.enable("test.child")
    with pytest.raises(ValueError, match="unknown module dependency"):
        manager.configure()
    with pytest.raises(ValueError, match="cycle"):
        manager.register(echo_definition("test.parent", "test.parent", ["test.child"]))
    assert "test.parent" not in manager.definitions
    manager.register(echo_definition("test.parent", "test.parent"))
    manager.enable("test.parent")
    manager.enable("test.child")
    before = dict(manager.catalog)
    with pytest.raises(ValueError, match="depend"):
        manager.disable("test.parent")
    with pytest.raises(ValueError, match="disabled"):
        manager.configure(["test.parent"])
    with pytest.raises(ValueError, match="unknown disabled"):
        manager.configure(["test.missing"])
    assert manager.catalog == before
    manager.disable("test.child")
    manager.disable("test.parent")
    assert not manager.catalog


@pytest.mark.parametrize("case", ["model_extra","schema","callback","reference","mixed_reference","output","duplicate_output"])
def test_registration_contract_checks(case):
    manager = ModuleManager({}, {})
    definition = echo_definition()
    registration = definition.registrations[0]
    if case == "model_extra":
        from pydantic import BaseModel
        class Loose(BaseModel):
            right: DataRef
        registration = replace(registration, model=Loose)
    elif case == "schema":
        registration = replace(registration, spec=registration.spec.model_copy(update={"input_schema":{}}))
    elif case == "callback":
        registration = replace(registration, preflight="not callable")
    elif case in {"reference", "mixed_reference"}:
        class Scalar(StrictModel):
            right: str
        class Mixed(StrictModel):
            right: DataRef | int
        model = Scalar if case == "reference" else Mixed
        registration = replace(registration, model=model, spec=registration.spec.model_copy(update={"input_schema":model.model_json_schema()}))
    else:
        registration = replace(registration, spec=registration.spec.model_copy(update={"output_kind":"Raster" if case == "output" else "Feature|Feature"}))
    with pytest.raises(ValueError):
        manager.register(ModuleDefinition(definition.manifest, (registration,)))
    assert not manager.definitions


def test_extension_executes_workflow_right_point_and_downstream_field_query(installed_module):
    source = upload()
    response = client.post("/v1/workflows", json=graph([
        {"id":"echo","tool_id":"test.echo","input":{"right":source}},
        {"id":"filter","tool_id":"vector.query","input":{"source":{"node_id":"echo"},"field":"count","operator":"gte","value":7}}
    ]))
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "succeeded"
    body = client.get("/v1/artifacts/"+response.json()["final_artifact_id"]).json()
    assert body["features"][0]["id"] == "source-id"
    assert body["metadata"]["tool_version"] == "2.1.0"
    echo_run = client.get("/v1/runs/"+response.json()["nodes"][0]["run_id"]).json()
    assert echo_run["tool_version"] == "1.0.0" and echo_run["sources"][0]["id"] == source["id"]


@pytest.mark.parametrize("mask_kind", ["Point", "Polygon"])
def test_extension_mask_contract_checked_before_writes(installed_module, isolated_store, mask_kind):
    mask = upload(mask_kind)
    source = upload()
    response = client.post("/v1/workflows", json=graph([
        {"id":"echo","tool_id":"test.echo","input":{"right":mask}},
        {"id":"intersect","tool_id":"vector.intersection","input":{"left":source,"right":{"node_id":"echo"}}}
    ]))
    if mask_kind == "Point":
        assert response.status_code == 422 and not isolated_store.list_runs() and not isolated_store.list_workflows()
    else:
        assert response.status_code == 201 and response.json()["status"] == "succeeded"


def test_unknown_fields_are_explicitly_conservative(installed_module, isolated_store, monkeypatch):
    source = upload()
    registration = registry._REGISTRY["test.echo"]
    monkeypatch.setitem(registry._REGISTRY, "test.echo", replace(registration, preflight=None))
    response = client.post("/v1/workflows", json=graph([
        {"id":"echo","tool_id":"test.echo","input":{"right":source}},
        {"id":"filter","tool_id":"vector.query","input":{"source":{"node_id":"echo"},"field":"count","operator":"eq","value":7}}
    ]))
    assert response.status_code == 422 and "unknown" in response.text and "contract" in response.text
    assert not isolated_store.list_runs() and not isolated_store.list_workflows()


def test_disabled_extension_has_no_new_writes_but_old_results_remain(installed_module, isolated_store):
    source = upload()
    response = client.post("/v1/runs", json={"tool_id":"test.echo","input":{"right":source}})
    assert response.status_code == 201
    record = response.json()
    installed_module.disable("test.echo")
    before = len(isolated_store.list_runs())
    assert client.post("/v1/runs", json={"tool_id":"test.echo","input":{"right":source}}).status_code == 404
    assert client.post("/v1/workflows", json=graph([{"id":"echo","tool_id":"test.echo","input":{"right":source}}])).status_code == 422
    assert len(isolated_store.list_runs()) == before and not isolated_store.list_workflows()
    assert client.get("/v1/runs/"+record["id"]).status_code == 200
    assert client.get("/v1/artifacts/"+record["artifact_id"]).status_code == 200
    assert "test.echo" not in {item["id"] for item in client.get("/v1/tools").json()["tools"]}


def test_jev_eligibility_is_module_owned_and_disable_removes_candidate(installed_module, monkeypatch):
    captured = []
    def choose(goal, candidates, **metadata):
        captured.append([item["id"] for item in candidates])
        ids = captured[-1]+["unsupported"]
        return {"choice":"unsupported","confidence":1,"probabilities":{id:1 if id=="unsupported" else 0 for id in ids},"model":"fixture","usage":{},"decision_scope":"registered_tool_selection"}
    monkeypatch.setattr(main, "choose_tool", choose)
    assert client.post("/v1/decisions/tool", json={"goal":"echo"}).status_code == 200
    assert "test.echo" not in captured[-1]
    source = upload()
    assert client.post("/v1/decisions/tool", json={"goal":"echo","dataset_id":source["id"]}).status_code == 200
    assert "test.echo" in captured[-1]
    installed_module.disable("test.echo")
    assert client.post("/v1/decisions/tool", json={"goal":"echo","dataset_id":source["id"]}).status_code == 200
    assert "test.echo" not in captured[-1]


def test_no_eligible_tools_is_controlled_503_without_model_call(monkeypatch):
    monkeypatch.setattr(registry, "_REGISTRY", {})
    monkeypatch.setattr(main, "choose_tool", lambda *args, **kwargs: pytest.fail("model must not be called"))
    response = client.post("/v1/decisions/tool", json={"goal":"anything"})
    assert response.status_code == 503 and response.json()["detail"] == "no eligible registered tools"


@pytest.mark.parametrize("disabled,expected", [("data.catalog",75),("vector.analysis",73),("vector.analysis,data.catalog",72),("vector.analysis,vector.operations,data.catalog,raster.analysis,insar.analysis,map.cartography,terrain.analysis,spectral.analysis,qgis.processing,data.postgis,python.gis,earthengine.cloud",0),("vector.operations",39),("test.unknown",None)])
def test_startup_disabled_configuration_in_fresh_process(disabled, expected):
    code = "import json; from app.main import tools,modules; print(json.dumps({'count':len(tools()['tools']),'modules':[m.model_dump() for m in modules()['modules']]}))"
    result = subprocess.run([sys.executable,"-c",code], env={**os.environ,"GEOSPACE_DISABLED_MODULES":disabled}, capture_output=True, text=True, timeout=10)
    if expected is None:
        assert result.returncode != 0 and "unknown disabled module" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        body = json.loads(result.stdout)
        assert body["count"] == expected
        assert {item["id"] for item in body["modules"] if not item["enabled"]} == set(disabled.split(","))


@pytest.mark.parametrize("disabled", [False, True])
def test_new_module_needs_only_composition_entry_not_core_loader_change(disabled):
    code = '''import json
from app import builtin_modules, modules, registry
from app.schemas import GeoModuleSpec, GeoToolSpec, StrictModel
class Input(StrictModel):
    title: str
spec = GeoToolSpec(id="test.startup", name="Startup fixture", description="Test-only",
    input_schema=Input.model_json_schema(), version="1.0.0", output_kind="DatasetSummary", output_media_type="application/json")
registration = registry.Registration(spec, Input, lambda data, store: ({"type":"DatasetSummary","title":data.title}, []), (), eligibility=lambda primary,secondary: True)
definition = modules.ModuleDefinition(GeoModuleSpec(id="test.extension",name="Startup extension",version="1.0.0",description="Test-only",tool_ids=[spec.id]), (registration,))
original = builtin_modules.module_definitions
builtin_modules.module_definitions = lambda: [*original(), definition]
modules.bootstrap()
print(json.dumps({"tools":[tool.id for tool in registry.list_tools()], "modules":[m.model_dump() for m in modules.list_modules()], "registered":registry.get_registration(spec.id) is not None}))
'''
    result = subprocess.run([sys.executable,"-c",code], env={**os.environ,"GEOSPACE_DISABLED_MODULES":"test.extension" if disabled else ""}, capture_output=True,text=True,timeout=10)
    assert result.returncode == 0, result.stderr
    body = json.loads(result.stdout)
    assert body["tools"][:4] == ["vector.buffer","data.describe","vector.query","vector.intersection"]
    assert body["registered"] == (not disabled)
    assert set(body["tools"]) == {tool.id for tool in registry.list_tools()} | ({"test.startup"} if not disabled else set())
    assert next(m for m in body["modules"] if m["id"]=="test.extension")["enabled"] == (not disabled)
