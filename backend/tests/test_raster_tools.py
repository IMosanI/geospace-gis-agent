"""True dispatcher and persisted raster DAG checks on deterministic synthetic data."""
import sqlite3
import xml.etree.ElementTree as ET
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.store import Store
from app.raster_core import opened, band_values
from app.resource_demo import demo_rasters

client = TestClient(app)

@pytest.fixture
def sources(isolated_store):
    result = demo_rasters()
    for descriptor, blob in result:
        isolated_store.save_raster(descriptor, blob)
    return [{"kind": "raster", "id": d.id} for d, _ in result]

def run(tool, data):
    response = client.post("/v1/runs", json={"tool_id": tool, "input": data})
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["status"] == "succeeded", record
    return record, client.get("/v1/artifacts/" + record["artifact_id"]).json()

def ndvi(source):
    return {"source": source, "red_band": 1, "nir_band": 2, "quality_band": 3, "quality_values": [4]}

def test_ndvi_ground_truth_and_single_calibration(sources, isolated_store):
    record, artifact = run("raster.ndvi", ndvi(sources[0]))
    meta = artifact["metadata"]
    assert meta["valid_count"] == 4000
    assert meta["excluded_count"] == 96
    assert meta["maximum"] == pytest.approx(.6)
    assert meta["mean"] == pytest.approx((944*.5 + 1024*.6)/4000)
    descriptor, blob = isolated_store.get_raster(artifact["raster"]["id"])
    with opened(blob) as ds:
        assert ds.scales == (1,)
        assert ds.offsets == (0,)
        values, valid = band_values(ds, 1)
        assert not valid[:8, :8].any()
        assert not valid[5:9, 10:14].any()
        assert not valid[40:44, 40:44].any()
        assert values[20, 20] == pytest.approx(.6)
        assert values[50, 20] == 0
    _, threshold = run("raster.threshold", {"source": {"kind": "artifact", "id": record["artifact_id"]}, "minimum": .4, "maximum": 1})
    assert threshold["metadata"]["selected_count"] == 1968

def test_insar_explicit_units_sign_and_regions(sources, isolated_store):
    parameters = {"source": sources[1], "quantity": "velocity", "unit": "mm/year",
                  "positive_direction": "away", "reference": "synthetic stable pixel"}
    _, normalized = run("insar.normalize", parameters)
    _, blob = isolated_store.get_raster(normalized["raster"]["id"])
    with opened(blob) as ds:
        values, valid = band_values(ds, 1)
        assert values[8, 9] == -25
        assert values[22, 22] == 35
        assert valid.sum() == 1020
    _, anomaly = run("insar.anomaly", {**parameters, "absolute_threshold_mm": 15})
    assert anomaly["metadata"]["selected_pixels"] == 136
    assert len(anomaly["features"]) == 2
    assert anomaly["metadata"]["output_positive_direction"] == "toward"
    assert all(f["properties"]["unit"] == "mm/year" for f in anomaly["features"])

def graph(source):
    return {"schema_version": "1.0.0", "name": "synthetic raster chain", "nodes": [
        {"id": "index", "tool_id": "raster.ndvi", "input": ndvi(source)},
        {"id": "mask", "tool_id": "raster.threshold", "input": {"source": {"node_id": "index"}, "minimum": .4, "maximum": 1}},
        {"id": "summary", "tool_id": "raster.stats", "input": {"source": {"node_id": "mask"}}},
        {"id": "points", "tool_id": "raster.points", "input": {"source": {"node_id": "mask"}, "minimum": 1, "maximum": 1, "max_features": 2000}}],
        "output_node_id": "points"}

def test_raster_dag_real_math_points_and_restart(sources, isolated_store):
    response = client.post("/v1/workflows", json=graph(sources[0]))
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["status"] == "succeeded", result
    outputs = {step["node_id"] if "node_id" in step else step["id"]: client.get("/v1/artifacts/"+step["artifact_id"]).json() for step in result["nodes"]}
    assert outputs["summary"]["metadata"]["mean"] == pytest.approx(1968/4000)
    points = outputs["points"]["features"]
    assert len(points) == 1968
    assert points[0]["properties"]["value"] == 1
    row, col = points[0]["properties"]["row"], points[0]["properties"]["column"]
    assert points[0]["geometry"]["coordinates"] == pytest.approx([114.16+(col+.5)*.0005, 22.34-(row+.5)*.0005])
    restarted = Store(isolated_store.path)
    assert restarted.get_workflow(result["id"]).status == "succeeded"
    assert restarted.get_artifact(result["final_artifact_id"])[0] == outputs["points"]

@pytest.mark.parametrize("failure", ["band", "vector-reference"])
def test_invalid_raster_graph_preflight_has_no_writes(sources, isolated_store, failure):
    request = graph(sources[0])
    if failure == "band":
        request["nodes"][0]["input"]["nir_band"] = 4
    else:
        request["nodes"][1]["tool_id"] = "vector.query"
        request["nodes"][1]["input"] = {"source": {"node_id": "index"}, "field": "value", "operator": "eq", "value": 1}
    response = client.post("/v1/workflows", json=request)
    assert response.status_code == 422, response.text
    assert isolated_store.list_runs() == []
    assert isolated_store.list_workflows() == []
    assert len(isolated_store.list_rasters()) == 2

def test_svg_escape_and_point_geometry():
    uploaded = client.post("/v1/datasets", json={"name": "map", "geojson": {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [114.1, 22.3]}, "properties": {}}]}}).json()
    record, artifact = run("map.compose", {"source": {"kind": "dataset", "id": uploaded["id"]},
                          "title": "<script>& title", "legend": "A & B"})
    response = client.get(artifact["download_url"])
    assert response.status_code == 200
    root = ET.fromstring(response.content)
    ns = {"s": "http://www.w3.org/2000/svg"}
    assert root.find("s:text", ns).text == "<script>& title"
    assert root.findall(".//s:script", ns) == []
    assert len(root.findall("s:circle", ns)) == 1  # legend remains outside the clipped map frame
    map_group = root.find("s:g[@clip-path]", ns)
    assert map_group is not None and map_group.attrib["clip-path"] == "url(#map-frame)"
    assert len(map_group.findall("s:circle", ns)) == 1
    assert root.find("s:defs/s:clipPath/s:rect", ns).attrib["width"] == "960"
    assert b"center-latitude" not in response.content

def test_save_run_failure_rolls_back_staged_raster(sources, isolated_store, monkeypatch):
    original = isolated_store.save_run
    def fail_serialization(record, artifact, media_type, **kwargs):
        if kwargs.get("raster"):
            artifact = {**artifact, "invalid_json": float("nan")}
        return original(record, artifact, media_type, **kwargs)
    monkeypatch.setattr(isolated_store, "save_run", fail_serialization)
    with pytest.raises(ValueError):
        client.post("/v1/runs", json={"tool_id": "raster.ndvi", "input": ndvi(sources[0])})
    assert len(isolated_store.list_rasters()) == 2
    assert isolated_store.list_runs() == []
    with sqlite3.connect(isolated_store.path) as connection:
        assert connection.execute("SELECT count(*) FROM artifacts").fetchone()[0] == 0


def test_nonaligned_clip_includes_both_intersected_pixels(isolated_store):
    from app.raster_core import encode, describe
    from rasterio.transform import from_origin
    blob = encode([[10, 20, 30, 40]], [[True, True, True, True]],
                  from_origin(110, 25, 1, 1), "EPSG:4326")
    descriptor = describe(blob, "tiny outward crop")
    isolated_store.save_raster(descriptor, blob)
    _, artifact = run("raster.clip", {"source": {"kind": "raster", "id": descriptor.id},
                                     "bbox": [111.8, 24.1, 112.2, 24.9]})
    out, result = isolated_store.get_raster(artifact["raster"]["id"])
    assert (out.width, out.height) == (2, 1)
    assert tuple(out.bounds) == (111, 24, 113, 25)
    with opened(result) as ds:
        values, valid = band_values(ds, 1)
        assert values.tolist() == [[20, 30]]
        assert valid.all()
    assert artifact["metadata"]["crop_policy"] == "outward aligned pixel coverage"


def test_direct_clip_invalid_band_has_no_writes(sources, isolated_store):
    response = client.post("/v1/runs", json={"tool_id": "raster.clip", "input": {
        "source": sources[1], "band": 2, "bbox": [114.16, 22.325, 114.17, 22.335]}})
    assert response.status_code == 422, response.text
    assert isolated_store.list_runs() == []
    assert len(isolated_store.list_rasters()) == 2


@pytest.mark.parametrize("field", ["title", "legend"])
@pytest.mark.parametrize("text", ["bad\x00text", "bad\x0btext", "bad\ufffetext", "   "])
def test_map_rejects_invalid_xml_text_without_run_or_asset(field, text, isolated_store):
    upload = client.post("/v1/datasets", json={"name": "map", "geojson": {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [114, 22]}, "properties": {}}]}})
    response = client.post("/v1/runs", json={"tool_id": "map.compose", "input": {
        "source": {"kind": "dataset", "id": upload.json()["id"]}, field: text}})
    assert response.status_code == 422, response.text
    assert isolated_store.list_runs() == []
    with sqlite3.connect(isolated_store.path) as connection:
        assert connection.execute("SELECT count(*) FROM artifact_assets").fetchone()[0] == 0


def test_nonempty_map_fits_real_features_outside_declared_empty_fallback():
    uploaded = client.post("/v1/datasets", json={"name": "outside source raster", "geojson": {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [114.7, 22.33]}, "properties": {}}]}}).json()
    _, artifact = run("map.compose", {"source": {"kind": "dataset", "id": uploaded["id"]}, "extent": [114.16, 22.324, 114.176, 22.34]})
    assert artifact["bbox"][0] < 114.7 < artifact["bbox"][2]
    svg = ET.fromstring(client.get(artifact["download_url"]).content)
    ns = {"s": "http://www.w3.org/2000/svg"}
    mark = svg.find("s:g/s:circle", ns)
    assert mark is not None
    assert 64 <= float(mark.attrib["cx"]) <= 1024
    assert 100 <= float(mark.attrib["cy"]) <= 740
