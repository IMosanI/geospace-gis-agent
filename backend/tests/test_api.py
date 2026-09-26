from fastapi.testclient import TestClient
from pyproj import Geod

from app.main import app

client = TestClient(app)
geod = Geod(ellps="WGS84")


def test_registry_and_chinese_buffer_request():
    listing = client.get("/v1/tools")
    assert listing.status_code == 200
    assert listing.json()["tools"][0]["id"] == "vector.buffer"
    payload = {
        "tool_id": "vector.buffer",
        "prompt": "请在这个点周围做 1 公里缓冲区",
        "input": {
            "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]},
            "distance": 1,
            "unit": "km",
        },
        "context": {"client": "web", "crs": "EPSG:4326"},
    }
    response = client.post("/v1/runs", json=payload)
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "succeeded"
    assert run["tool_id"] == "vector.buffer"
    run_id = run["id"]
    artifact_id = run["artifact_id"]
    assert client.get(f"/v1/runs/{run_id}").json() == run

    artifact_response = client.get(f"/v1/artifacts/{artifact_id}")
    assert artifact_response.status_code == 200
    artifact = artifact_response.json()
    assert artifact["type"] == "Feature"
    assert artifact["geometry"]["type"] == "Polygon"
    assert artifact["properties"]["distance_m"] == 1000
    ring = artifact["geometry"]["coordinates"][0]
    assert len(ring) == 129
    assert ring[0] == ring[-1]
    for lon, lat in ring[::16]:
        _, _, distance_m = geod.inv(114.1694, 22.3193, lon, lat)
        assert abs(distance_m - 1000) < 0.02


def test_english_request_with_coordinate_and_metres():
    response = client.post(
        "/v1/runs",
        json={
            "prompt": "Create a 500 m buffer around this point",
            "input": {"coordinate": [-73.9857, 40.7484], "distance": 500, "unit": "m"},
            "context": {"client": "mobile"},
        },
    )
    assert response.status_code == 201
    run = response.json()
    artifact_id = run["artifact_id"]
    artifact = client.get(f"/v1/artifacts/{artifact_id}").json()
    assert artifact["properties"]["distance_m"] == 500
    assert run["context"]["client"] == "mobile"


def test_rejects_ambiguous_or_invalid_geographic_inputs():
    cases = [
        {"coordinate": [181, 0], "distance": 100, "unit": "m"},
        {"coordinate": [0, 91], "distance": 100, "unit": "m"},
        {"coordinate": [0, 0], "distance": 0, "unit": "m"},
        {"coordinate": [0, 0], "distance": 101, "unit": "km"},
        {"coordinate": [0, 0], "distance": 100, "unit": "feet"},
        {"coordinate": [0, 0], "geometry": {"type": "Point", "coordinates": [0, 0]}, "distance": 1},
        {"distance": 1},
    ]
    for case in cases:
        response = client.post("/v1/runs", json={"input": case})
        assert response.status_code == 422, case


def test_rejects_unknown_tool_and_missing_records():
    payload = {"tool_id": "raster.magic", "input": {"coordinate": [0, 0], "distance": 1}}
    assert client.post("/v1/runs", json=payload).status_code == 404
    assert client.get("/v1/runs/no-such-run").status_code == 404
    assert client.get("/v1/artifacts/no-such-artifact").status_code == 404


def test_cors_allows_local_web_client():
    response = client.options(
        "/v1/runs",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_rejects_antimeridian_and_polar_buffers_before_execution():
    cases = [
        ([179.999, 0], "antimeridian"),
        ([-179.999, 0], "antimeridian"),
        ([0, 90], "pole"),
        ([0, -90], "pole"),
    ]
    for coordinate, expected in cases:
        response = client.post(
            "/v1/runs",
            json={"input": {"coordinate": coordinate, "distance": 10, "unit": "km"}},
        )
        assert response.status_code == 422
        assert expected in str(response.json()).lower()


def test_allows_nearby_buffer_when_it_stays_inside_bounds():
    response = client.post(
        "/v1/runs",
        json={"input": {"coordinate": [179, 0], "distance": 10, "unit": "km"}},
    )
    assert response.status_code == 201
