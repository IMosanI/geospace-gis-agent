"""Resource binary APIs preserve exact bytes and enforce decoded bounds."""
import hashlib
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import main, raster_core
from app.resource_demo import demo_rasters
from app.store import Store

client = TestClient(app)

def test_upload_download_preview_metadata_and_restart(isolated_store):
    _, blob = demo_rasters()[0]
    response = client.post("/v1/rasters?name=synthetic-upload", content=blob, headers={"Content-Type": "image/tiff"})
    assert response.status_code == 201, response.text
    descriptor = response.json()
    assert descriptor["version"] == "sha256:" + hashlib.sha256(blob).hexdigest()
    assert descriptor["byte_size"] == len(blob)
    id = descriptor["id"]
    assert client.get("/v1/rasters/"+id).json() == descriptor
    download = client.get("/v1/rasters/"+id+"/download.tif")
    assert download.content == blob
    assert download.headers["content-type"] == "image/tiff"
    preview = client.get("/v1/rasters/"+id+"/preview.png")
    assert preview.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert preview.headers["content-type"] == "image/png"
    assert client.get("/v1/rasters/"+id+"/preview.png?band=4").status_code == 422
    restarted = Store(isolated_store.path)
    assert restarted.get_raster(id)[1] == blob
    assert restarted.get_raster(id)[0].version == descriptor["version"]

@pytest.mark.parametrize("blob", [b"/etc/passwd", b"<VRTDataset/>", b"II*\x00broken"])
def test_invalid_upload_has_no_resource_writes(blob, isolated_store):
    response = client.post("/v1/rasters", content=blob)
    assert response.status_code == 422, response.text
    assert isolated_store.list_rasters() == []

def test_upload_stream_bound_and_decoded_bound(monkeypatch, isolated_store):
    _, blob = demo_rasters()[0]
    monkeypatch.setattr(main, "MAX_RASTER_BYTES", len(blob)-1)
    assert client.post("/v1/rasters", content=blob).status_code == 413
    monkeypatch.setattr(main, "MAX_RASTER_BYTES", len(blob))
    monkeypatch.setattr(raster_core, "MAX_PIXELS", 4000)
    assert client.post("/v1/rasters", content=blob).status_code == 422
    assert isolated_store.list_rasters() == []

def test_missing_resource_and_asset():
    assert client.get("/v1/rasters/missing").status_code == 404
    assert client.get("/v1/rasters/missing/download.tif").status_code == 404
    assert client.get("/v1/rasters/missing/preview.png").status_code == 404
    assert client.get("/v1/artifacts/missing/assets/map.svg").status_code == 404


def stac_item():
    return {"type": "Feature", "stac_version": "1.0.0", "id": "synthetic-item",
            "collection": "sentinel-2-l2a", "geometry": {"type": "Polygon", "coordinates": [
                [[114, 22], [115, 22], [115, 23], [114, 23], [114, 22]]]},
            "properties": {"datetime": "2024-01-15T00:00:00Z", "eo:cloud_cover": 12},
            "assets": {"red": {"href": "https://example.com/red.tif", "type": "image/tiff",
                              "roles": ["data"], "eo:bands": [{"common_name": "red"}],
                              "raster:bands": [{"scale": .0001, "offset": -.1}]},
                       "signed": {"href": "https://example.com/nir.tif?token=secret"},
                       "local": {"href": "file:///etc/passwd"}}}


def test_stac_provider_normalization_metadata_only_and_restart(monkeypatch, isolated_store):
    from app.stac_resources import SafeHTTP
    calls = []
    def provider(self, url, budget):
        calls.append(url)
        return {"type": "FeatureCollection", "features": [stac_item()], "links": [{"rel": "next", "href": "https://example.com/next"}]}
    monkeypatch.setattr(SafeHTTP, "get_json", provider)
    response = client.post("/v1/resources/stac/search", json={"bbox": [114, 22, 115, 23]})
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["truncated"] is True
    item = result["items"][0]
    assert item["bounds"] == [114, 22, 115, 23]
    assets = {a["key"]: a for a in item["assets"]}
    assert assets["red"]["scale"] == .0001
    assert assets["red"]["offset"] == -.1
    assert assets["red"]["common_name"] == "red"
    assert assets["red"]["availability"] == "metadata_only"
    assert assets["signed"]["url"] is None
    assert assets["local"]["url"] is None
    assert len(calls) == 1 and "/search?" in calls[0]
    assert isolated_store.list_rasters() == []
    assert Store(isolated_store.path).list_resources() == [item]
    again = client.post("/v1/resources/stac/search", json={"bbox": [114, 22, 115, 23]}).json()
    assert again["items"][0]["version"] == item["version"]


@pytest.mark.parametrize("bad", ["duplicate", "collection", "version"])
def test_stac_invalid_provider_batch_has_no_writes(monkeypatch, isolated_store, bad):
    from app.stac_resources import SafeHTTP
    item = stac_item()
    features = [item]
    if bad == "duplicate":
        features.append(dict(item))
    elif bad == "collection":
        item["collection"] = "different"
    else:
        item["stac_version"] = "0.9.0"
    monkeypatch.setattr(SafeHTTP, "get_json", lambda *args: {"type": "FeatureCollection", "features": features})
    response = client.post("/v1/resources/stac/search", json={"bbox": [114, 22, 115, 23]})
    assert response.status_code >= 400
    assert isolated_store.list_resources() == []


@pytest.mark.parametrize("properties", [
    {"datetime": "2024-01-15T00:00:00"},
    {"datetime": None, "start_datetime": "2024-01-15T00:00:00", "end_datetime": "2024-01-16T00:00:00Z"},
    {"datetime": None, "start_datetime": "2024-01-16T00:00:00Z", "end_datetime": "2024-01-15T00:00:00Z"},
])
def test_stac_rejects_naive_or_reversed_provider_time_without_writes(monkeypatch, isolated_store, properties):
    from app.stac_resources import SafeHTTP
    item = stac_item()
    item["properties"] = properties
    monkeypatch.setattr(SafeHTTP, "get_json", lambda *args: {"type": "FeatureCollection", "features": [item]})
    response = client.post("/v1/resources/stac/search", json={"bbox": [114, 22, 115, 23]})
    assert response.status_code >= 400, response.text
    assert isolated_store.list_resources() == []


@pytest.mark.parametrize("tool", ["raster.describe", "raster.stats"])
def test_selected_band_preview_matches_requested_band(tool, isolated_store):
    from app.raster_core import encode
    from rasterio.transform import from_origin
    blob = encode([[[0, 1], [2, 3]], [[3, 2], [1, 0]]],
                  [[True, True], [True, True]], from_origin(110, 25, .01, .01), "EPSG:4326")
    upload = client.post("/v1/rasters", content=blob)
    assert upload.status_code == 201, upload.text
    raster_id = upload.json()["id"]
    response = client.post("/v1/runs", json={"tool_id": tool, "input": {
        "source": {"kind": "raster", "id": raster_id}, "band": 2}})
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["status"] == "succeeded", record
    artifact = client.get("/v1/artifacts/"+record["artifact_id"]).json()
    assert artifact["metadata"]["selected_band"] == 2
    selected = client.get(artifact["preview"]["url"])
    band2 = client.get("/v1/rasters/"+raster_id+"/preview.png?band=2")
    band1 = client.get("/v1/rasters/"+raster_id+"/preview.png?band=1")
    assert selected.content == band2.content
    assert selected.content != band1.content


@pytest.mark.parametrize("malformed", ["zero-length", "duplicate"])
def test_malformed_tiff_scalar_tags_rejected_before_native_decode(monkeypatch, isolated_store, malformed):
    import struct
    entries = [(256, 4, 1, 1), (257, 4, 1, 1), (258, 4, 1, 8)]
    if malformed == "zero-length":
        entries[0] = (256, 4, 0, 1)
    else:
        entries.append((256, 4, 1, 1))
    blob = b"II*\x00"+struct.pack("<I", 8)+struct.pack("<H", len(entries))
    blob += b"".join(struct.pack("<HHII", *entry) for entry in entries)+struct.pack("<I", 0)
    calls = []
    def no_native_decode(*args, **kwargs):
        calls.append(True)
        raise AssertionError("native decoder was reached")
    monkeypatch.setattr(raster_core, "MemoryFile", no_native_decode)
    response = client.post("/v1/rasters", content=blob)
    assert response.status_code == 422, response.text
    assert calls == []
    assert isolated_store.list_rasters() == []
