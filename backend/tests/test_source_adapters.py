"""Real registry dispatch, static documents and shared transport/store guards."""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.schemas import SourceCreate, SourceImport, SourceCollection
from app.sources import OnlineSources, SourceError, get_online_sources
from app.source_adapter_registry import SourceAdapterRegistry, default_registry
from test_sources import FakeHTTP, Response, fc, feature, ROOT, discovery

GEO = "https://raw.githubusercontent.com/opengeos/leafmap/pinned/examples/data/us_cities.geojson"

@pytest.fixture
def client():
    with TestClient(app) as result:
        yield result
    app.dependency_overrides.pop(get_online_sources, None)

def create(client, fake):
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    response = client.post("/v1/sources", json={"name": "Static cities", "kind": "geojson", "endpoint": GEO})
    assert response.status_code == 201, response.text
    return response.json()

def fetch(client, source, **kwargs):
    return client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "data", "name": "Cities", **kwargs})

def test_geojson_static_snapshot_restart_origin_and_exact_bbox(client, isolated_store):
    boundary = feature("boundary", city="Edge")
    boundary["geometry"]["coordinates"] = [0, 0]
    false_positive = feature("line")
    false_positive["geometry"] = {"type": "LineString", "coordinates": [[-2, 0.5], [0.5, 3]]}
    outside = feature("outside")
    document = fc([boundary, false_positive, outside])
    fake = FakeHTTP([Response(document, media="text/plain"), Response(document, media="text/plain")])
    source = create(client, fake)
    assert source["collections"][0]["id"] == "data"
    result = fetch(client, source, bbox=[0, 0, 1, 1], max_features=1)
    assert result.status_code == 201, result.text
    descriptor = result.json()
    assert descriptor["feature_count"] == 1 and descriptor["source"]["page_count"] == 1
    assert descriptor["source"]["kind"] == "geojson" and descriptor["source"]["endpoint"] == GEO
    saved = client.get("/v1/datasets/" + descriptor["id"] + "/features").json()
    assert saved == fc([boundary])
    from app.store import Store
    restarted = Store(isolated_store.path)
    assert restarted.get_source(source["id"]).kind == "geojson"
    assert restarted.get_dataset(descriptor["id"])[0].version == descriptor["version"]
    run = client.post("/v1/runs", json={"tool_id": "data.describe", "input": {"dataset_id": descriptor["id"]}})
    assert run.status_code == 201 and run.json()["sources"][0]["origin"] == descriptor["source"]
    assert fake.calls == [GEO, GEO]

@pytest.mark.parametrize("document", [fc([]), fc([feature()])])
def test_geojson_empty_and_unfiltered(client, document):
    fake = FakeHTTP([document, document])
    source = create(client, fake)
    result = fetch(client, source)
    assert result.status_code == 201 and result.json()["feature_count"] == len(document["features"])

@pytest.mark.parametrize("extra", [
    {"crs": {"type": "name", "properties": {"name": "EPSG:3857"}}},
    {"links": [{"rel": "next", "href": "?offset=1"}]},
    {"numberMatched": 2}, {"numberReturned": 0}, {"numberMatched": True},
    {"exceededTransferLimit": True}, {"properties": {"exceededTransferLimit": True}},
    {"properties": {"exceededTransferLimit": "false"}},
])
def test_geojson_partial_crs_discovery_atomic(client, isolated_store, extra):
    fake = FakeHTTP([fc(**extra)])
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    result = client.post("/v1/sources", json={"name": "Bad", "kind": "geojson", "endpoint": GEO})
    assert result.status_code == 502
    assert isolated_store.list_sources() == []

@pytest.mark.parametrize("mutation", ["duplicate", "unsafe_integer", "overflow", "geometry", "feature_crs"])
def test_geojson_invalid_outside_bbox_is_rejected_before_filter(client, isolated_store, mutation):
    valid = feature("inside")
    valid["geometry"]["coordinates"] = [0, 0]
    bad = feature("outside")
    if mutation == "duplicate": bad["id"] = "inside"
    elif mutation == "unsafe_integer": bad["properties"]["value"] = 9007199254740992
    elif mutation == "overflow": bad["properties"]["value"] = float("inf")
    elif mutation == "geometry": bad["geometry"]["coordinates"] = [200, 35]
    else: bad["crs"] = {"type": "name", "properties": {"name": "EPSG:3857"}}
    fake = FakeHTTP([fc([valid]), fc([valid, bad])])
    source = create(client, fake)
    result = fetch(client, source, bbox=[0, 0, 1, 1])
    assert result.status_code == (413 if mutation == "unsafe_integer" else 502)
    assert isolated_store.list_datasets() == []

@pytest.mark.parametrize("document,response_status", [(fc([feature(1), feature(2)]), 413), (fc([feature()], numberMatched=2), 502)])
def test_geojson_import_cap_and_changed_partial_no_write(client, isolated_store, document, response_status):
    fake = FakeHTTP([fc(), document])
    source = create(client, fake)
    assert fetch(client, source, max_features=1).status_code == response_status
    assert isolated_store.list_datasets() == []

@pytest.mark.parametrize("phase", ["discover", "fetch"])
def test_geojson_header_crs_is_checked_every_response(client, isolated_store, phase):
    bad = Response(fc(), headers={"Content-Crs": "EPSG:3857"})
    fake = FakeHTTP([bad] if phase == "discover" else [fc(), bad])
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    if phase == "discover":
        assert client.post("/v1/sources", json={"name": "Bad", "kind": "geojson", "endpoint": GEO}).status_code == 502
    else:
        assert fetch(client, create(client, fake)).status_code == 502
    assert isolated_store.list_datasets() == []

class CustomAdapter:
    kind, name, description, version = "custom_test", "Custom", "Test adapter", "1"
    def discover(self, context, root):
        return [SourceCollection(id="custom", title="Custom")], False
    def fetch(self, context, source, request):
        return [feature("custom")], 1

def test_custom_adapter_real_api_registry_injection_and_shared_validation(client, isolated_store):
    fake = FakeHTTP([])
    adapter = CustomAdapter()
    fake.connector = OnlineSources(fake.http, SourceAdapterRegistry([adapter]))
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    result = client.post("/v1/sources", json={"name": "Custom", "kind": "custom_test", "endpoint": ROOT})
    assert result.status_code == 201, result.text
    source = result.json()
    result = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "custom", "name": "Custom snapshot"})
    assert result.status_code == 201 and result.json()["source"]["kind"] == "custom_test"
    adapter.fetch = lambda *args: ([feature("same"), feature("same")], 1)
    result = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "custom", "name": "Invalid"})
    assert result.status_code == 502 and len(isolated_store.list_datasets()) == 1
    adapter.fetch = lambda *args: ([feature("bad", value=9007199254740992)], 1)
    result = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "custom", "name": "Invalid"})
    assert result.status_code == 413 and len(isolated_store.list_datasets()) == 1
    assert fake.calls == []

def test_unknown_adapter_controlled_422_without_http(client):
    fake = FakeHTTP([])
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    result = client.post("/v1/sources", json={"name": "Unknown", "kind": "unknown", "endpoint": ROOT})
    assert result.status_code == 422 and fake.calls == []

def test_registry_rejects_duplicate_and_invalid_contract_atomically():
    original = default_registry()
    assert [item["kind"] for item in original.descriptors()] == ["ogc_features", "arcgis_features", "geojson"]
    with pytest.raises(ValueError, match="duplicate"):
        SourceAdapterRegistry([CustomAdapter(), CustomAdapter()])
    bad = CustomAdapter()
    bad.fetch = lambda: []
    with pytest.raises(ValueError, match="duplicate"):
        SourceAdapterRegistry([CustomAdapter(), bad])
    bad.kind = "invalid"
    with pytest.raises(ValueError, match="signature"):
        SourceAdapterRegistry([CustomAdapter(), bad])
    assert len(original.descriptors()) == 3

def test_adapter_descriptors_endpoint(client):
    response = client.get("/v1/source-adapters")
    assert response.status_code == 200
    adapters = response.json()["adapters"]
    assert [item["kind"] for item in adapters] == ["ogc_features", "arcgis_features", "geojson"]
    assert all(set(item) == {"kind", "name", "description", "version"} for item in adapters)

def test_text_plain_opt_in_does_not_weaken_protocol_mime():
    fake = FakeHTTP([Response(discovery(), media="text/plain")])
    with pytest.raises(SourceError, match="JSON"):
        fake.connector.discover(SourceCreate(name="OGC", kind="ogc_features", endpoint=ROOT))

@pytest.mark.parametrize("phase,limit", [("discover", 1024 * 1024), ("fetch", 5 * 1024 * 1024)])
def test_geojson_wire_byte_limits_atomic(client, isolated_store, phase, limit):
    big = Response(b" " * (limit + 1), media="text/plain")
    fake = FakeHTTP([big] if phase == "discover" else [fc(), big])
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    if phase == "discover":
        result = client.post("/v1/sources", json={"name": "Too big", "kind": "geojson", "endpoint": GEO})
    else:
        result = fetch(client, create(client, fake))
    assert result.status_code == 413 and isolated_store.list_datasets() == []

def test_geojson_absolute_document_feature_cap_before_bbox(client, isolated_store):
    fake = FakeHTTP([fc(), fc([feature(i) for i in range(10001)])])
    result = fetch(client, create(client, fake), bbox=[0, 0, 1, 1])
    assert result.status_code == 413 and isolated_store.list_datasets() == []

def test_geojson_import_descriptor_excluded_from_jev_metadata(client, monkeypatch):
    fake = FakeHTTP([fc(), fc()])
    descriptor = fetch(client, create(client, fake)).json()
    captured = {}
    def choose(goal, candidates, **metadata):
        captured.update(metadata)
        return {"choice": "data.describe", "confidence": 1, "probabilities": {"data.describe": 1}, "model": "fake", "usage": {}, "decision_scope": "registered_tool_selection"}
    monkeypatch.setattr("app.main.choose_tool", choose)
    result = client.post("/v1/decisions/tool", json={"goal": "Describe", "dataset_id": descriptor["id"]})
    assert result.status_code == 200 and "source" not in captured["dataset"]

def test_geojson_duplicate_json_members_are_rejected(client, isolated_store):
    fake = FakeHTTP([fc(), Response(b'{"type":"FeatureCollection","features":[],"numberMatched":1,"numberMatched":0}')])
    result = fetch(client, create(client, fake))
    assert result.status_code == 502 and isolated_store.list_datasets() == []


def test_source_adapter_versions_are_traceable_and_legacy_optional(client):
    from app.schemas import SourceRecord, SourceProvenance
    fake = FakeHTTP([fc(), fc()])
    source = create(client, fake)
    assert source["adapter_version"] == "1.0.0"
    descriptor = fetch(client, source).json()
    assert descriptor["source"]["adapter_version"] == "1.0.0"
    source.pop("adapter_version")
    assert SourceRecord.model_validate(source).adapter_version is None
    provenance = descriptor["source"]
    provenance.pop("adapter_version")
    assert SourceProvenance.model_validate(provenance).adapter_version is None


def test_custom_adapter_cannot_bypass_absolute_output_bytes(client, isolated_store, monkeypatch):
    monkeypatch.setattr("app.sources.MAX_DATASET_BYTES", 10 * 1024 * 1024)
    monkeypatch.setattr("app.data.MAX_DATASET_BYTES", 10 * 1024 * 1024)
    fake = FakeHTTP([])
    adapter = CustomAdapter()
    adapter.fetch = lambda context, source, request: ([feature("large", text="x" * (5 * 1024 * 1024))], 1)
    fake.connector = OnlineSources(fake.http, SourceAdapterRegistry([adapter]))
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    response = client.post("/v1/sources", json={"name": "Custom", "kind": "custom_test", "endpoint": ROOT})
    assert response.status_code == 201
    response = client.post("/v1/sources/" + response.json()["id"] + "/import", json={"collection_id": "custom", "name": "Large"})
    assert response.status_code == 413 and isolated_store.list_datasets() == [] and fake.calls == []


def test_custom_adapter_discovery_cannot_hide_truncated_collections(client):
    fake = FakeHTTP([])
    adapter = CustomAdapter()
    adapter.discover = lambda context, root: ([SourceCollection(id=str(i), title=str(i)) for i in range(101)], False)
    fake.connector = OnlineSources(fake.http, SourceAdapterRegistry([adapter]))
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    response = client.post("/v1/sources", json={"name": "Custom", "kind": "custom_test", "endpoint": ROOT})
    assert response.status_code == 201
    assert len(response.json()["collections"]) == 100 and response.json()["collections_truncated"] is True


@pytest.mark.parametrize("pages", [11, True, -1, 0])
def test_custom_adapter_invalid_page_metadata_atomic(client, isolated_store, pages):
    fake = FakeHTTP([])
    adapter = CustomAdapter()
    adapter.fetch = lambda context, source, request: ([feature()], pages)
    fake.connector = OnlineSources(fake.http, SourceAdapterRegistry([adapter]))
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    response = client.post("/v1/sources", json={"name": "Custom", "kind": "custom_test", "endpoint": ROOT})
    assert response.status_code == 201
    response = client.post("/v1/sources/" + response.json()["id"] + "/import", json={"collection_id": "custom", "name": "Invalid pages"})
    assert response.status_code == 502 and isolated_store.list_datasets() == [] and fake.calls == []


@pytest.mark.parametrize("truncated", [0, 1, "false", None])
def test_custom_adapter_invalid_truncation_metadata_atomic(client, isolated_store, truncated):
    fake = FakeHTTP([])
    adapter = CustomAdapter()
    adapter.discover = lambda context, root: ([SourceCollection(id="custom", title="Custom")], truncated)
    fake.connector = OnlineSources(fake.http, SourceAdapterRegistry([adapter]))
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    response = client.post("/v1/sources", json={"name": "Custom", "kind": "custom_test", "endpoint": ROOT})
    assert response.status_code == 502 and isolated_store.list_sources() == [] and fake.calls == []
