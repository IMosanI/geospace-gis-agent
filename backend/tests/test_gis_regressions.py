"""End-to-end checks for import diagnostics, initial extent and index calibration."""
import base64

import numpy as np
import pytest
from fastapi.testclient import TestClient
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.main import app


def tiff(values, scale):
    with MemoryFile() as mem:
        count, height, width = values.shape
        with mem.open(driver="GTiff", width=width, height=height, count=count,
                      crs="EPSG:32650", transform=from_origin(333000, 2860000, 10, 10),
                      dtype="uint16", compress="deflate") as ds:
            ds.write(values)
            ds.scales = (scale,) * count
        return mem.read()


def upload(client, blob):
    return client.post("/v1/files/import", json={
        "filename": "tile.tif", "content_base64": base64.b64encode(blob).decode()})


def test_oversize_is_distinct_from_decode_failure():
    with TestClient(app) as client:
        blob = tiff(np.zeros((1, 1348, 1224), dtype="uint16"), 1)
        response = upload(client, blob)
        assert response.status_code == 413
        assert all(term in response.text for term in ("1224×1348", f"{1224*1348:,}", "1,048,576", "分块上传"))
        broken = upload(client, blob[:12])
        assert broken.status_code == 422 and "解码失败" in broken.text


def test_first_layer_extent_and_index_calibration():
    with TestClient(app) as client:
        pixels = np.full((2, 100, 100), 500, dtype="uint16")
        pixels[:, :22] = 1500
        pixels[1] *= 2
        response = upload(client, tiff(pixels, .0001))
        assert response.status_code == 201, response.text
        descriptor = response.json()["descriptor"]
        project = client.post("/v1/projects", json={"name":"extent"}).json()
        resource = {"kind":"raster", "id":descriptor["id"]}
        layer = {"name":"image", "resource":dict(resource, version=descriptor["version"])}
        saved = client.post(f"/v1/projects/{project['id']}/layers", json=layer).json()
        assert saved["layers"][0]["style"]["raster"]["mode"] == "single"
        west, south, east, north = descriptor["bounds"]
        lon, lat = saved["view"]["center"]
        assert west < lon < east and south < lat < north
        params = {"source":resource, "red_band":1, "nir_band":2}
        def compute(**options):
            run = client.post("/v1/runs", json={"tool_id":"raster.ndvi","input":dict(params, **options)}).json()
            return client.get("/v1/artifacts/"+run["artifact_id"]).json()
        default = compute()
        assert not default["warnings"] and default["metadata"]["mean"] == pytest.approx(1/3)
        assert default["metadata"]["valid_count"] == 10000
        wrong = compute(red_scale=.0001, nir_scale=.0001, red_offset=-.1, nir_offset=-.1)
        assert wrong["metadata"]["valid_count"] == 2200
        assert "78%" in wrong["warnings"][0] and "为负" in wrong["warnings"][1]
        excessive = compute(nir_scale=.01)
        assert excessive["metadata"]["valid_count"] == 10000
        assert "超过 1" in excessive["warnings"][0]


@pytest.mark.parametrize("tool,params,field,limit", [
    ("vector.buffer", {"coordinate":[114.9,25.8],"distance":-1}, "distance", "100 千米"),
    ("raster.kmeans", {"source":{"kind":"raster","id":"tile"},"classes":1}, "classes", "2 至 16"),
])
def test_actionable_tool_validation(tool, params, field, limit):
    with TestClient(app) as client:
        pid = client.post("/v1/projects",json={"name":"validation"}).json()["id"]
        payload = {"tool_id":tool,"input":params}
        for url, body in [("/v1/runs", payload), (f"/v1/projects/{pid}/tasks", dict(payload, request_key="validation"))]:
            result = client.post(url, json=body)
            assert result.status_code == 422 and "pydantic.dev" not in result.text
            assert field in result.json()["detail"] and limit in result.json()["detail"]
            assert result.json()["issues"][0]["field"] == field
