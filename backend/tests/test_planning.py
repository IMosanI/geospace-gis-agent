"""Bounded template plans compile against real resource contracts without running GIS."""
import json
import math
import sqlite3
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.resource_demo import demo_rasters
from app import planning

client = TestClient(app)


@pytest.fixture
def resources(isolated_store):
    rasters = demo_rasters()
    for descriptor, blob in rasters:
        isolated_store.save_raster(descriptor, blob)
    facilities = json.loads((Path(__file__).resolve().parents[2] / "examples/demo-facilities.geojson").read_text())
    response = client.post("/v1/datasets", json={"name": "Official synthetic facilities", "geojson": facilities})
    assert response.status_code == 201, response.text
    return {"dataset_id": response.json()["id"], "raster_id": rasters[0][0].id}, rasters[1][0].id


def choose(monkeypatch, choice, confidence=.9):
    seen = {}
    def fake(goal, candidates, **metadata):
        seen.update(goal=goal, candidates=candidates, metadata=metadata)
        return {"choice": choice, "confidence": confidence, "probabilities": {item["id"]: confidence if item["id"] == choice else 0 for item in candidates}, "model": "mock-jev", "usage": {}}
    monkeypatch.setattr(planning, "choose_tool", fake)
    return seen


def counts(store):
    with sqlite3.connect(store.path) as db:
        return {table: db.execute("SELECT count(*) FROM " + table).fetchone()[0] for table in ("runs", "artifacts", "raster_datasets", "workflows")}


@pytest.mark.parametrize("template,tools", [
    ("workflow.vegetation", ["raster.ndvi", "raster.threshold", "raster.stats", "raster.points", "map.compose"]),
    ("workflow.insar_facilities", ["insar.normalize", "insar.anomaly", "vector.buffer", "vector.intersection", "map.compose"]),
    ("workflow.facility_coverage", ["vector.query", "vector.query", "vector.buffer", "vector.intersection", "map.compose"]),
])
def test_templates_compile_and_save_without_execution(monkeypatch, resources, isolated_store, template, tools):
    selected, deformation = resources
    request = {**selected, "goal": "学校医院 3 km 范围，NDVI >= 0.4"}
    if template == "workflow.insar_facilities":
        request.update(raster_id=deformation, goal="LOS异常 >= 15 mm/year，缓冲 300 m")
    seen = choose(monkeypatch, template)
    before = counts(isolated_store)
    response = client.post("/v1/plans", json=request)
    assert response.status_code == 201, response.text
    plan = response.json()
    nodes = plan["graph"]["nodes"]
    assert [node["tool_id"] for node in nodes] == tools
    assert plan["graph"]["output_node_id"] == "map"
    assert plan["decision"]["decision_scope"] == "workflow_template_selection"
    assert counts(isolated_store) == before
    assert isolated_store.list_plans()[0]["id"] == plan["id"]
    metadata = json.dumps(seen["metadata"])
    assert "features" not in metadata and "provenance" not in metadata and "asset_url" not in metadata
    if template == "workflow.vegetation":
        assert nodes[0]["input"]["quality_band"] == 3
        assert nodes[3]["input"]["minimum"] == nodes[3]["input"]["maximum"] == 1
    elif template == "workflow.insar_facilities":
        assert nodes[0]["input"]["reference"] == "合成参考点（非真实观测）"
        assert nodes[1]["input"]["unit"] == "mm/year"
        assert nodes[1]["input"]["positive_direction"] == "toward"
        assert nodes[2]["input"]["distance"] == 300
    else:
        assert [node["input"]["value"] for node in nodes[:2]] == ["school", "hospital"]
        assert nodes[2]["input"]["distance"] == 3000


@pytest.mark.parametrize("goal,minimum,maximum,operator", [
    ("NDVI >= 0.4", .4, 1., "gte"), ("NDVI <= 0.4", -1., .4, "lte"),
    ("NDVI > 0.4", math.nextafter(.4, math.inf), 1., "gt"),
    ("NDVI < 0.4", -1., math.nextafter(.4, -math.inf), "lt"),
])
def test_comparison_boundaries(monkeypatch, resources, goal, minimum, maximum, operator):
    choose(monkeypatch, "workflow.vegetation")
    response = client.post("/v1/plans", json={**resources[0], "goal": goal})
    assert response.status_code == 201, response.text
    plan = response.json()
    mask = plan["graph"]["nodes"][1]["input"]
    assert (mask["minimum"], mask["maximum"]) == (minimum, maximum)
    assert plan["parameters"]["comparison"] == operator


@pytest.mark.parametrize("patch", [
    {"dataset_id": "missing"}, {"raster_id": "missing"}, {"threshold": 1.1},
    {"threshold": True}, {"distance_m": True}, {"distance_m": 0}, {"distance_m": 100001},
])
def test_invalid_parameters_never_save(monkeypatch, resources, isolated_store, patch):
    choose(monkeypatch, "workflow.vegetation")
    response = client.post("/v1/plans", json={**resources[0], "goal": "NDVI >= 0.4", **patch})
    assert response.status_code in (400, 404, 422), response.text
    assert isolated_store.list_plans() == []


def test_invalid_insar_unit_never_saves(monkeypatch, resources, isolated_store):
    choose(monkeypatch, "workflow.insar_facilities")
    response = client.post("/v1/plans", json={**resources[0], "raster_id": resources[1], "goal": "LOS异常阈值 15", "insar": {"quantity": "velocity", "unit": "mm", "positive_direction": "away", "reference": "stable synthetic reference"}})
    assert response.status_code in (400, 422), response.text
    assert isolated_store.list_plans() == []


def test_velocity_unit_is_not_buffer_distance(monkeypatch, resources):
    choose(monkeypatch, "workflow.insar_facilities")
    response = client.post("/v1/plans", json={**resources[0], "raster_id": resources[1], "goal": "LOS异常大于 15 mm/year"})
    assert response.status_code == 201, response.text
    assert response.json()["parameters"]["distance_m"] == 300


def test_unavailable_template_rejected_and_unsupported_preserves_uncertainty(monkeypatch, resources, isolated_store):
    seen = choose(monkeypatch, "workflow.insar_facilities")
    response = client.post("/v1/plans", json={**resources[0], "goal": "分析数据"})
    assert response.status_code == 503, response.text
    assert "workflow.insar_facilities" not in {c["id"] for c in seen["candidates"]}
    assert isolated_store.list_plans() == []
    choose(monkeypatch, "unsupported", .51)
    response = client.post("/v1/plans", json={**resources[0], "goal": "任意SAR反演"})
    assert response.status_code == 201, response.text
    assert response.json()["graph"] is None
    assert response.json()["decision"]["confidence"] == .51


def test_raster_route_forwards_only_derived_metadata(monkeypatch, isolated_store):
    from app import main
    descriptor, blob = demo_rasters()[0]
    descriptor = descriptor.model_copy(update={"provenance": {"secret_pixel_values": [987654321], "asset_url": "https://private.example/asset.tif"}})
    isolated_store.save_raster(descriptor, blob)
    captured = {}
    def fake(goal, candidates, **metadata):
        captured.update(candidates=candidates, metadata=metadata)
        return {"choice": "unsupported", "confidence": .52, "probabilities": {"unsupported": .52}, "model": "mock-jev", "usage": {}, "decision_scope": "registered_tool_selection"}
    monkeypatch.setattr(main, "choose_tool", fake)
    response = client.post("/v1/decisions/tool", json={"goal": "inspect selected raster", "raster_id": descriptor.id})
    assert response.status_code == 200, response.text
    raster = captured["metadata"]["raster"]
    assert raster["id"] == descriptor.id
    assert raster["count"] == 3
    assert raster["bands"][0]["scale"] == .0001
    assert "raster.ndvi" in {candidate["id"] for candidate in captured["candidates"]}
    text = json.dumps(captured)
    assert "private.example" not in text and "987654321" not in text
    assert "provenance" not in raster and "pixels" not in raster and "source" not in raster
    assert counts(isolated_store)["runs"] == 0


@pytest.mark.parametrize("text,expected", [
    ("学校医院缓冲 2 km", 2000), ("学校医院缓冲 2 公里范围", 2000),
    ("学校医院缓冲 2 千米范围", 2000), ("学校医院缓冲 250 米范围", 250),
    ("学校医院缓冲 250 m", 250),
])
def test_positive_distance_units(monkeypatch, resources, text, expected):
    choose(monkeypatch, "workflow.facility_coverage")
    response = client.post("/v1/plans", json={**resources[0], "goal": text})
    assert response.status_code == 201, response.text
    assert response.json()["parameters"]["distance_m"] == expected


def test_explicit_insar_semantics_override_demo_metadata(monkeypatch, resources):
    choose(monkeypatch, "workflow.insar_facilities")
    explicit = {"quantity": "velocity", "unit": "m/year", "positive_direction": "toward", "reference": "user-declared synthetic reference"}
    response = client.post("/v1/plans", json={**resources[0], "raster_id": resources[1], "goal": "LOS异常阈值 15", "insar": explicit})
    assert response.status_code == 201, response.text
    assert all(response.json()["graph"]["nodes"][0]["input"][key] == value for key, value in explicit.items())


def test_templates_missing_registered_tools_reject_before_model(monkeypatch, resources, isolated_store):
    from app import registry
    monkeypatch.delitem(registry._REGISTRY, "map.compose")
    def forbidden(*args, **kwargs):
        pytest.fail("No legal template remains; model selection must not be called")
    monkeypatch.setattr(planning, "choose_tool", forbidden)
    before = counts(isolated_store)
    response = client.post("/v1/plans", json={**resources[0], "goal": "NDVI >= 0.4"})
    assert response.status_code == 422, response.text
    assert isolated_store.list_plans() == []
    assert counts(isolated_store) == before


def test_nested_insar_source_override_rejected_before_model_or_writes(monkeypatch, resources, isolated_store):
    def forbidden(*args, **kwargs):
        pytest.fail("An input source override must fail before model selection")
    monkeypatch.setattr(planning, "choose_tool", forbidden)
    before = counts(isolated_store)
    response = client.post("/v1/plans", json={**resources[0], "raster_id": resources[1], "goal": "LOS异常阈值 15", "insar": {"source": {"kind": "raster", "id": resources[0]["raster_id"]}, "quantity": "velocity", "unit": "mm/year", "positive_direction": "away", "reference": "synthetic reference"}})
    assert response.status_code == 422, response.text
    assert isolated_store.list_plans() == []
    assert counts(isolated_store) == before
