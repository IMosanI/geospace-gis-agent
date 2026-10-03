"""Controlled HTTP/DNS only. Source integration uses the real dispatcher and tmp SQLite."""

import io
import json
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.schemas import SourceCreate, SourceImport
from app.sources import Budget, OnlineSources, SafeHTTP, SourceError, get_online_sources
from app.store import Store

ROOT = "https://demo.pygeoapi.io/stable"
ARC = "https://sampleserver6.arcgisonline.com/arcgis/rest/services/Test/FeatureServer"


def feature(identifier=1, **properties):
    return {"type": "Feature", "id": identifier, "geometry": {"type": "Point", "coordinates": [-120, 35]},
            "properties": {"objectid": identifier, "value": 10, **properties}}


def fc(items=None, **extra):
    return {"type": "FeatureCollection", "features": [feature()] if items is None else items, **extra}


class Response:
    def __init__(self, body, status=200, media="application/json", headers=None):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.status = status
        self.headers = {"Content-Type": media, **(headers or {})}
        self.stream = io.BytesIO(self.body)

    def getheader(self, key, default=None):
        return self.headers.get(key, default)

    def read(self, size):
        return self.stream.read(size)


class FakeHTTP:
    def __init__(self, bodies, *, resolver=None, clock=None):
        self.bodies = list(bodies)
        self.calls = []
        self.resolve_calls = []

        def resolve(host):
            self.resolve_calls.append(host)
            return resolver(host) if resolver else ["8.8.8.8"]

        @contextmanager
        def opener(url, addresses, timeout):
            self.calls.append(url)
            item = self.bodies.pop(0)
            yield item if isinstance(item, Response) else Response(item)

        self.http = SafeHTTP(resolver=resolve, opener=opener, clock=clock)
        self.connector = OnlineSources(self.http)


def ogc_record(connector):
    return connector.discover(SourceCreate(name="Observations", kind="ogc_features", endpoint=ROOT))


def discovery(count=1):
    return {"collections": [{"id": "obs" if i == 0 else str(i), "title": "Observations", "itemType": "feature"} for i in range(count)]}


def arc_metadata(**extra):
    return {"type": "Feature Layer", "capabilities": "Query", "supportedQueryFormats": "JSON, geoJSON",
            "objectIdField": "objectid", "fields": [{"name": "objectid", "type": "esriFieldTypeOID"}],
            "maxRecordCount": 1, "advancedQueryCapabilities": {"supportsPagination": True, "supportsOrderBy": True}, **extra}


@pytest.fixture
def client():
    with TestClient(app) as result:
        yield result
    app.dependency_overrides.pop(get_online_sources, None)


def connect(client, fake, kind="ogc_features", endpoint=ROOT):
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    response = client.post("/v1/sources", json={"name": "Online test", "kind": kind, "endpoint": endpoint})
    assert response.status_code == 201, response.text
    return response.json()


def test_ogc_snapshot_dispatch_restart_and_jev_compact(client, isolated_store, monkeypatch):
    fake = FakeHTTP([discovery(), fc([feature(1)], numberMatched=2, numberReturned=1,
                                   links=[{"rel": "next", "href": "?offset=1"}]),
                     fc([feature(2)], numberMatched=2, numberReturned=1)])
    source = connect(client, fake)
    result = client.post("/v1/sources/" + source["id"] + "/import",
                         json={"collection_id": "obs", "name": "Snapshot", "bbox": [-125, 32, -114, 42], "max_features": 2})
    assert result.status_code == 201, result.text
    descriptor = result.json()
    assert descriptor["source"]["complete"] is True
    assert descriptor["source"]["page_count"] == 2
    assert len(fake.resolve_calls) == 3
    assert "bbox=-125.0%2C32.0%2C-114.0%2C42.0" in fake.calls[1]
    saved = client.get("/v1/datasets/" + descriptor["id"] + "/features").json()
    assert set(saved) == {"type", "features"} and len(saved["features"]) == 2
    restarted = Store(isolated_store.path)
    assert restarted.get_source(source["id"]).collections[0].id == "obs"
    assert restarted.get_dataset(descriptor["id"])[0].source.page_count == 2
    for tool, inputs in [
        ("data.describe", {"dataset_id": descriptor["id"]}),
        ("vector.query", {"source": {"kind": "dataset", "id": descriptor["id"]}, "bbox": [-125, 32, -114, 42]}),
        ("vector.buffer", {"source": {"kind": "dataset", "id": descriptor["id"]}, "distance": 100, "unit": "m"}),
    ]:
        run = client.post("/v1/runs", json={"tool_id": tool, "input": inputs})
        assert run.status_code == 201, run.text
        assert run.json()["sources"][0]["origin"] == descriptor["source"]
        assert run.json()["sources"][0]["version"] == descriptor["version"]
    captured = {}

    def choose(goal, candidates, **metadata):
        captured.update(metadata)
        return {"choice": "data.describe", "confidence": 1, "probabilities": {"data.describe": 1},
                "model": "fake", "usage": {}, "decision_scope": "registered_tool_selection"}

    monkeypatch.setattr("app.main.choose_tool", choose)
    decision = client.post("/v1/decisions/tool", json={"goal": "Describe snapshot", "dataset_id": descriptor["id"]})
    assert decision.status_code == 200
    assert "source" not in captured["dataset"]


def test_arcgis_ordered_count_pages_and_params(client):
    fake = FakeHTTP([{"layers": [{"id": 0, "name": "Quakes"}]}, arc_metadata(), {"count": 2},
                     fc([feature(2)], exceededTransferLimit=True), fc([feature(7)])])
    source = connect(client, fake, "arcgis_features", ARC)
    result = client.post("/v1/sources/" + source["id"] + "/import",
                         json={"collection_id": "0", "name": "Quakes", "max_features": 2, "bbox": [-125, 32, -114, 42]})
    assert result.status_code == 201, result.text
    assert result.json()["source"]["page_count"] == 2
    for call in fake.calls[-2:]:
        params = parse_qs(urlsplit(call).query)
        assert params["f"] == ["geojson"] and params["outSR"] == ["4326"]
        assert params["returnZ"] == ["false"] and params["returnM"] == ["false"]
        assert params["where"] == ["1=1"] and params["orderByFields"] == ["objectid ASC"]
    assert parse_qs(urlsplit(fake.calls[-1]).query)["resultOffset"] == ["1"]


@pytest.mark.parametrize("kind", ["ogc_features", "arcgis_features"])
def test_empty_is_success(client, kind):
    bodies = [discovery(), fc([], numberMatched=0, numberReturned=0)] if kind == "ogc_features" else [
        {"layers": [{"id": 0, "name": "Empty"}]}, arc_metadata(), {"count": 0}]
    fake = FakeHTTP(bodies)
    source = connect(client, fake, kind, ROOT if kind == "ogc_features" else ARC)
    response = client.post("/v1/sources/" + source["id"] + "/import",
                           json={"collection_id": "obs" if kind == "ogc_features" else "0", "name": "Empty"})
    assert response.status_code == 201
    assert response.json()["feature_count"] == 0
    assert response.json()["source"]["page_count"] == (1 if kind == "ogc_features" else 0)


@pytest.mark.parametrize("body,status", [
    (fc(numberMatched=1001), 413),
    (fc(numberReturned=2), 502),
    (fc(numberMatched=True), 502),
    (fc(numberMatched="1"), 502),
    (fc(numberMatched=2), 502),
    (fc([feature(), feature()]), 502),
    (fc([feature(False)]), 502),
    (fc([feature(9007199254740992)]), 502),
    (fc(crs={"type": "name", "properties": {"name": "EPSG:3857"}}), 502),
    (fc([{"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [200, 10]}}]), 502),
    (fc(links=[{"rel": "next", "href": "https://sampleserver6.arcgisonline.com/stable/collections/obs/items"}]), 502),
    (fc(links=[{"rel": "next", "href": "/other"}]), 502),
    (fc(links=[{"rel": "next", "href": "?token=secret"}, {"rel": "next", "href": "?offset=1"}]), 502),
    ({"error": {"message": "secret"}}, 502),
    (Response(b"<html>secret</html>", media="text/html"), 502),
    (Response(b"{}", status=302, headers={"Location": "http://127.0.0.1/secret"}), 502),
    (Response(b"{}", headers={"Content-Length": str(6 * 1024 * 1024)}), 413),
])
def test_ogc_errors_atomic_and_safe(client, isolated_store, body, status):
    source = connect(client, FakeHTTP([discovery(), body]))
    response = client.post("/v1/sources/" + source["id"] + "/import",
                           json={"collection_id": "obs", "name": "No partial"})
    assert response.status_code == status, response.text
    assert isolated_store.list_datasets() == []
    assert "secret" not in response.text


def test_cycles_and_final_cap(client, isolated_store):
    initial = ROOT + "/collections/obs/items?f=json&limit=1000"
    fake = FakeHTTP([discovery(), fc(links=[{"rel": "next", "href": initial}])])
    source = connect(client, fake)
    response = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "obs", "name": "Cycle"})
    assert response.status_code == 502
    assert isolated_store.list_datasets() == []
    fake = FakeHTTP([discovery(), fc(links=[{"rel": "next", "href": "?offset=1"}])])
    source = connect(client, fake)
    response = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "obs", "name": "Cap", "max_features": 1})
    assert response.status_code == 413


@pytest.mark.parametrize("value", [True, "2", 1.5, 0, 10001])
def test_strict_limit(value):
    with pytest.raises(ValidationError):
        SourceImport(collection_id="obs", name="Test", max_features=value)


@pytest.mark.parametrize("bbox", [[False, 0, 1, 1], ["0", 0, 1, 1], [0, 0, 0, 1], [0, -91, 1, 1], [0, 0, float("inf"), 1]])
def test_strict_bbox(bbox):
    with pytest.raises(ValidationError):
        SourceImport(collection_id="obs", name="Test", bbox=bbox)


@pytest.mark.parametrize("endpoint", [
    "http://demo.pygeoapi.io/stable", "https://127.0.0.1/stable", "https://[::1]/stable",
    "https://demo.pygeoapi.io:444/stable", "https://user:secret@demo.pygeoapi.io/stable",
    "https://demo.pygeoapi.io/stable?key=secret", "https://demo.pygeoapi.io/stable#x",
    "https://demo.pygeoapi.io.evil.test/stable", "https://demo.pygeoapi.io/stable\n",
    "https://demo.pygeoapi.io/%2e%2e/secret", r"https://demo.pygeoapi.io/\evil",
])
def test_unsafe_endpoint_no_io(client, isolated_store, endpoint):
    fake = FakeHTTP([])
    app.dependency_overrides[get_online_sources] = lambda: fake.connector
    response = client.post("/v1/sources", json={"name": "Unsafe", "kind": "ogc_features", "endpoint": endpoint})
    assert response.status_code == 422
    assert fake.calls == [] and isolated_store.list_sources() == []


@pytest.mark.parametrize("addresses", [["127.0.0.1"], ["8.8.8.8", "192.168.1.1"], ["::1"], ["198.18.1.59"], []])
def test_private_dns_never_connects(addresses):
    fake = FakeHTTP([], resolver=lambda _: addresses)
    with pytest.raises(SourceError):
        ogc_record(fake.connector)
    assert fake.calls == []


def test_dns_checked_every_request(client, isolated_store):
    answers = iter([["8.8.8.8"], ["127.0.0.1"]])
    fake = FakeHTTP([discovery()], resolver=lambda _: next(answers))
    source = connect(client, fake)
    response = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "obs", "name": "Later DNS"})
    assert response.status_code == 502 and len(fake.calls) == 1
    assert isolated_store.list_datasets() == []


def test_collections_cap_and_bbox_crs(client):
    data = discovery(101)
    data["collections"][0]["extent"] = {"spatial": {"bbox": [[-10, -5, 10, 5]]}}
    data["collections"][1]["extent"] = {"spatial": {"bbox": [[0, 0, 1000, 1000]], "crs": "EPSG:3857"}}
    source = connect(client, FakeHTTP([data]))
    assert len(source["collections"]) == 100 and source["collections_truncated"] is True
    assert source["collections"][0]["bbox"] == [-10, -5, 10, 5]
    assert source["collections"][1]["bbox"] is None


def test_requests_missing_mismatch_limits(client, isolated_store):
    assert client.get("/v1/sources/missing").status_code == 404
    assert client.post("/v1/sources/missing/import", json={}).status_code == 404
    source = connect(client, FakeHTTP([discovery()]))
    assert client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "other", "name": "Wrong"}).status_code == 422
    assert client.post("/v1/sources", content=b"x" * 16385).status_code == 413
    assert client.post("/v1/sources/" + source["id"] + "/import", content=b"x" * 16385).status_code == 413
    assert isolated_store.list_datasets() == []


def test_stream_size_and_deadline():
    fake = FakeHTTP([Response(b" " * 11)])
    with pytest.raises(SourceError) as error:
        fake.http.get_json(ROOT, Budget(fake.http, 10))
    assert error.value.status_code == 413
    times = iter([0, 61])
    fake = FakeHTTP([], clock=lambda: next(times))
    with pytest.raises(SourceError) as error:
        fake.http.get_json(ROOT, Budget(fake.http, 10))
    assert error.value.status_code == 413 and fake.calls == []


@pytest.mark.parametrize("metadata,count,pages,status", [
    (arc_metadata(supportedQueryFormats="JSON"), 1, [], 502),
    (arc_metadata(capabilities="Editing"), 1, [], 502),
    (arc_metadata(objectIdField="objectid;delete"), 1, [], 502),
    (arc_metadata(advancedQueryCapabilities={"supportsPagination": False}), 2, [], 502),
    (arc_metadata(), True, [], 502),
    (arc_metadata(), 1001, [], 413),
    (arc_metadata(), 1, [fc([feature()], exceededTransferLimit=True)], 502),
    (arc_metadata(), 2, [fc([feature()])], 502),
    (arc_metadata(), 2, [fc([feature(2)], exceededTransferLimit=True), fc([feature(1)])], 502),
])
def test_arcgis_failure_atomic(client, isolated_store, metadata, count, pages, status):
    fake = FakeHTTP([{"layers": [{"id": 0, "name": "Layer"}]}, metadata, {"count": count}, *pages])
    source = connect(client, fake, "arcgis_features", ARC)
    response = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "0", "name": "No partial"})
    assert response.status_code == status, response.text
    assert isolated_store.list_datasets() == []


def test_page_limit(client, isolated_store):
    pages = [fc([feature(i)], links=[{"rel": "next", "href": "?offset=" + str(i)}]) for i in range(1, 11)]
    source = connect(client, FakeHTTP([discovery(), *pages]))
    response = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "obs", "name": "Too many"})
    assert response.status_code == 413
    assert isolated_store.list_datasets() == []


def test_backward_descriptor_and_local_run_has_no_origin(client):
    response = client.post("/v1/datasets", json={"name": "Local", "geojson": fc()})
    descriptor = response.json()
    assert descriptor["source"] is None
    run = client.post("/v1/runs", json={"tool_id": "data.describe", "input": {"dataset_id": descriptor["id"]}})
    assert "origin" not in run.json()["sources"][0]


def test_doh_fixed_resolver_public_addresses(monkeypatch):
    import httpx
    from app.sources import _doh_resolve
    calls = []

    def respond(request):
        calls.append(request)
        query = dict(request.url.params)
        assert request.url.host == "dns.google" and request.url.path == "/resolve"
        assert query["name"] == "demo.pygeoapi.io"
        assert query["edns_client_subnet"] == "0.0.0.0/0" and query["cd"] == "false"
        kind = 1 if query["type"] == "A" else 28
        address = "8.8.8.8" if kind == 1 else "2001:4860:4860::8888"
        return httpx.Response(200, json={"Status": 0, "TC": False, "Answer": [{"type": kind, "data": address}]})

    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    assert _doh_resolve("demo.pygeoapi.io") == ["8.8.8.8", "2001:4860:4860::8888"]
    assert len(calls) == 2


@pytest.mark.parametrize("body,status,headers", [
    ({"Status": 0, "TC": False, "Answer": [{"type": 1, "data": "127.0.0.1"}]}, 200, {}),
    ({"Status": 0, "TC": True}, 200, {}),
    ({"Status": 2, "TC": False}, 200, {}),
    ({"Status": False, "TC": False}, 200, {}),
    ({"Status": 0, "TC": False, "Answer": [{"type": 1, "data": "not an IP"}]}, 200, {}),
    ({"Status": 0, "TC": False, "Answer": [{"type": 1, "data": "::1"}]}, 200, {}),
    ({"Status": 0, "TC": False, "Answer": [{"type": 1, "data": "224.0.0.1"}]}, 200, {}),
    ({"Status": 0, "TC": False}, 302, {"Location": "http://127.0.0.1"}),
    ({"Status": 0, "TC": False, "padding": "x" * 65536}, 200, {}),
])
def test_doh_failures_normalized(monkeypatch, body, status, headers):
    import httpx
    from app.sources import _doh_resolve
    original = httpx.Client
    transport = httpx.MockTransport(lambda _: httpx.Response(status, json=body, headers=headers))
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=transport, **kwargs))
    with pytest.raises(SourceError):
        _doh_resolve("demo.pygeoapi.io")


def test_arcgis_collection_transfer_marker_and_duplicate_id(client, isolated_store):
    fake = FakeHTTP([{"layers": [{"id": 0, "name": "Quakes"}]}, arc_metadata(), {"count": 2},
                     fc([feature(1)], properties={"exceededTransferLimit": True}),
                     fc([feature(2)], properties={"exceededTransferLimit": False})])
    source = connect(client, fake, "arcgis_features", ARC)
    assert client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "0", "name": "Quakes"}).status_code == 201
    duplicate = feature(2)
    duplicate["id"] = 1
    fake = FakeHTTP([{"layers": [{"id": 0, "name": "Quakes"}]}, arc_metadata(), {"count": 2},
                     fc([feature(1)], exceededTransferLimit=True), fc([duplicate])])
    source = connect(client, fake, "arcgis_features", ARC)
    before = len(isolated_store.list_datasets())
    assert client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "0", "name": "Quakes"}).status_code == 502
    assert len(isolated_store.list_datasets()) == before


def test_old_descriptor_without_source_reads(isolated_store):
    from app.data import describe_collection
    descriptor = describe_collection("Old", fc())
    isolated_store.save_dataset(descriptor, fc())
    data = descriptor.model_dump(mode="json", exclude={"source"})
    with isolated_store._connect() as connection:
        connection.execute("UPDATE datasets SET descriptor = ? WHERE id = ?", (json.dumps(data), descriptor.id))
    loaded = Store(isolated_store.path).get_dataset(descriptor.id)[0]
    assert loaded.source is None and loaded.version == descriptor.version


def test_shutdown_or_navigation_does_not_undo_saved_import(client, isolated_store):
    source = connect(client, FakeHTTP([discovery(), fc()]))
    response = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "obs", "name": "Saved"})
    assert response.status_code == 201
    # Client state is intentionally absent from the server import transaction.
    # A later reload can recover both connection and complete saved snapshot.
    restarted = Store(isolated_store.path)
    assert restarted.get_source(source["id"]) is not None
    assert restarted.get_dataset(response.json()["id"])[0].feature_count == 1


def test_next_restores_original_bbox_format_limit_and_normalizes(client):
    fake = FakeHTTP([discovery(),
                     fc([feature(1)], numberMatched=2, links=[{"rel": "next", "href": "?offset=01"}]),
                     fc([feature(2)], numberMatched=2)])
    source = connect(client, fake)
    result = client.post("/v1/sources/" + source["id"] + "/import",
                         json={"collection_id": "obs", "name": "Bounded query", "bbox": [-125, 32, -114, 42], "max_features": 2})
    assert result.status_code == 201, result.text
    query = parse_qs(urlsplit(fake.calls[-1]).query)
    assert query == {"f": ["json"], "limit": ["2"], "offset": ["1"], "bbox": ["-125.0,32.0,-114.0,42.0"]}
    assert result.json()["source"]["query_bbox"] == [-125, 32, -114, 42]


@pytest.mark.parametrize("query", [
    "offset=1&filter=drop", "offset=1&where=1%3D1", "offset=1&cql=secret", "offset=1&token=secret",
    "offset=1&api_key=secret", "offset=1&f=html", "offset=1&bbox=-124,32,-114,42",
    "offset=1&bbox=-125,32,nan,42", "offset=1&bbox=-125,32,-114,42&bbox=-120,32,-114,42",
    "offset=1&limit=10000", "offset=1&offset=2", "offset=9007199254740992", "cursor=%0asecret",
])
def test_unsafe_pagination_query_never_sent_or_saved(client, isolated_store, query):
    fake = FakeHTTP([discovery(), fc([feature(1)], numberMatched=2, links=[{"rel": "next", "href": "?" + query}])])
    source = connect(client, fake)
    result = client.post("/v1/sources/" + source["id"] + "/import",
                         json={"collection_id": "obs", "name": "Unsafe next", "bbox": [-125, 32, -114, 42], "max_features": 2})
    assert result.status_code == 502, result.text
    assert len(fake.calls) == 2 and isolated_store.list_datasets() == []
    assert "secret" not in result.text


def test_next_cannot_add_bbox_to_unfiltered_query(client, isolated_store):
    fake = FakeHTTP([discovery(), fc([feature(1)], links=[{"rel": "next", "href": "?offset=1&bbox=-125,32,-114,42"}])])
    source = connect(client, fake)
    result = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "obs", "name": "Entire query"})
    assert result.status_code == 502 and len(fake.calls) == 2
    assert isolated_store.list_datasets() == []


@pytest.mark.parametrize("header", [
    "<http://www.opengis.net/def/crs/EPSG/0/3857>",
    "EPSG:3857",
    "<http://www.opengis.net/def/crs/OGC/1.3/CRS84>, <http://www.opengis.net/def/crs/EPSG/0/4326>",
    "<http://www.opengis.net/def/crs/OGC/1.3/CRS84>, <http://www.opengis.net/def/crs/EPSG/0/3857>",
    "", "unknown", "EPSG:4326\r\nContent-Type: text/html",
])
def test_header_only_crs_errors_are_atomic(client, isolated_store, header):
    # The coordinates fit lon/lat numerically, so geometry range validation
    # alone cannot identify their incorrectly declared projected CRS.
    fake = FakeHTTP([discovery(), Response(fc(), headers={"Content-Crs": header})])
    source = connect(client, fake)
    result = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "obs", "name": "Wrong CRS"})
    assert result.status_code == 502
    assert isolated_store.list_datasets() == []


@pytest.mark.parametrize("header", [
    "<http://www.opengis.net/def/crs/OGC/1.3/CRS84>",
    "<http://www.opengis.net/def/crs/EPSG/0/4326>", "EPSG:4326", "OGC:CRS84",
])
def test_explicit_wgs84_content_crs_is_accepted(client, header):
    fake = FakeHTTP([discovery(), Response(fc(), headers={"Content-Crs": header})])
    source = connect(client, fake)
    assert client.post("/v1/sources/" + source["id"] + "/import",
                       json={"collection_id": "obs", "name": "WGS84"}).status_code == 201


def test_content_crs_second_page_and_body_conflict_are_atomic(client, isolated_store):
    fake = FakeHTTP([discovery(), fc([feature(1)], numberMatched=2, links=[{"rel": "next", "href": "?offset=1"}]),
                     Response(fc([feature(2)], numberMatched=2), headers={"Content-Crs": "EPSG:3857"})])
    source = connect(client, fake)
    assert client.post("/v1/sources/" + source["id"] + "/import",
                       json={"collection_id": "obs", "name": "Second page CRS"}).status_code == 502
    fake = FakeHTTP([discovery(), Response(fc(crs={"type": "name", "properties": {"name": "EPSG:3857"}}),
                                         headers={"Content-Crs": "EPSG:4326"})])
    source = connect(client, fake)
    assert client.post("/v1/sources/" + source["id"] + "/import",
                       json={"collection_id": "obs", "name": "Conflicting CRS"}).status_code == 502
    assert isolated_store.list_datasets() == []


def test_arcgis_content_crs_header_is_checked(client, isolated_store):
    fake = FakeHTTP([{"layers": [{"id": 0, "name": "Quakes"}]}, arc_metadata(), {"count": 1},
                     Response(fc(), headers={"Content-Crs": "<http://www.opengis.net/def/crs/EPSG/0/3857>"})])
    source = connect(client, fake, "arcgis_features", ARC)
    response = client.post("/v1/sources/" + source["id"] + "/import", json={"collection_id": "0", "name": "ArcGIS CRS"})
    assert response.status_code == 502
    assert isolated_store.list_datasets() == []


def test_real_http_response_slow_body_obeys_absolute_deadline(monkeypatch):
    """A socketpair exercises actual HTTPResponse buffering without networking."""
    import http.client
    import socket
    import threading
    import time
    import app.sources as module

    monkeypatch.setattr(module, "DEADLINE_SECONDS", 0.2)
    monkeypatch.setattr(module, "REQUEST_SECONDS", 0.1)
    reader, writer = socket.socketpair()

    def drip():
        try:
            writer.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 7\r\n\r\n")
            for byte in b'{"a":1}':
                time.sleep(0.08)
                writer.sendall(bytes([byte]))
        except OSError:
            pass
        finally:
            writer.close()

    @contextmanager
    def opener(url, addresses, timeout):
        reader.settimeout(timeout)
        response = http.client.HTTPResponse(reader)
        response.begin()
        try:
            yield response
        finally:
            response.close()
            reader.close()

    threading.Thread(target=drip, daemon=True).start()
    safe = SafeHTTP(resolver=lambda _: ["8.8.8.8"], opener=opener)
    started = time.monotonic()
    with pytest.raises(SourceError):
        safe.get_json(ROOT, Budget(safe, 1024))
    elapsed = time.monotonic() - started
    assert elapsed < 0.4, elapsed


@pytest.mark.parametrize("framing", ["headers", "chunked"])
def test_real_transport_watchdog_interrupts_slow_headers_and_chunk_framing(monkeypatch, framing):
    import http.client
    import socket
    import threading
    import time
    import app.sources as module

    monkeypatch.setattr(module, "DEADLINE_SECONDS", 0.2)
    monkeypatch.setattr(module, "REQUEST_SECONDS", 0.1)
    reader, writer = socket.socketpair()
    connections = []

    class LocalConnection:
        def __init__(self, host, addresses, timeout):
            self.sock = reader
            self.sock.settimeout(timeout)
            connections.append(self)

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            response = http.client.HTTPResponse(self.sock)
            response.begin()
            return response

        def close(self):
            self.sock.close()

    monkeypatch.setattr(module, "_PinnedHTTPS", LocalConnection)

    def drip():
        try:
            if framing == "headers":
                writer.sendall(b"HTTP/1.1 200 OK\r\nX-Slow: ")
                slow = b"never finishing header"
            else:
                writer.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n")
                slow = b"00000000000000000007"
            for byte in slow:
                time.sleep(0.08)
                writer.sendall(bytes([byte]))
        except OSError:
            pass
        finally:
            writer.close()

    threading.Thread(target=drip, daemon=True).start()
    safe = SafeHTTP(resolver=lambda _: ["8.8.8.8"])
    started = time.monotonic()
    with pytest.raises(SourceError):
        safe.get_json(ROOT, Budget(safe, 1024))
    elapsed = time.monotonic() - started
    assert elapsed < 0.35, elapsed
    assert connections


@pytest.mark.parametrize("aaaa", [
    {"Status": 2, "TC": False},
    {"Status": 0, "TC": False, "Answer": [{"type": 28, "data": "::1"}]},
])
def test_doh_a_success_followed_by_aaaa_failure_is_rejected(monkeypatch, aaaa):
    import httpx
    from app.sources import _doh_resolve
    calls = []

    def respond(request):
        calls.append(dict(request.url.params)["type"])
        value = {"Status": 0, "TC": False, "Answer": [{"type": 1, "data": "8.8.8.8"}]} if calls[-1] == "A" else aaaa
        return httpx.Response(200, json=value)

    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    with pytest.raises(SourceError):
        _doh_resolve("demo.pygeoapi.io")
    assert calls == ["A", "AAAA"]


def test_dns_mode_switch_and_unknown_configuration(monkeypatch):
    import app.sources as module
    monkeypatch.setenv("GEOSPACE_SOURCE_DNS", "google_doh")
    calls = []
    monkeypatch.setattr(module, "_doh_resolve", lambda host: calls.append(host) or ["8.8.8.8"])
    assert module._resolve("demo.pygeoapi.io") == ["8.8.8.8"]
    assert calls == ["demo.pygeoapi.io"]
    monkeypatch.setenv("GEOSPACE_SOURCE_DNS", "unknown")
    with pytest.raises(SourceError):
        module._resolve("demo.pygeoapi.io")


@pytest.mark.parametrize("mode", ["system", "google_doh"])
def test_dns_resolution_has_absolute_request_bound(monkeypatch, mode):
    import time
    import app.sources as module
    monkeypatch.setenv("GEOSPACE_SOURCE_DNS", mode)
    monkeypatch.setattr(module, "REQUEST_SECONDS", 0.02)

    def stalled(*args, **kwargs):
        time.sleep(0.08)
        return ["8.8.8.8"] if mode == "google_doh" else [(None, None, None, None, ("8.8.8.8", 443))]

    if mode == "system":
        monkeypatch.setattr(module.socket, "getaddrinfo", stalled)
    else:
        monkeypatch.setattr(module, "_doh_resolve", stalled)
    started = time.monotonic()
    with pytest.raises(SourceError):
        module._resolve("demo.pygeoapi.io")
    assert time.monotonic() - started < 0.065


def test_late_dns_wait_uses_remaining_fetch_deadline(monkeypatch):
    import time
    import app.sources as module
    monkeypatch.setenv("GEOSPACE_SOURCE_DNS", "system")
    monkeypatch.setattr(module, "DEADLINE_SECONDS", 0.05)
    monkeypatch.setattr(module, "REQUEST_SECONDS", 0.2)

    def stalled(*args, **kwargs):
        time.sleep(0.15)
        return [(None, None, None, None, ("8.8.8.8", 443))]

    monkeypatch.setattr(module.socket, "getaddrinfo", stalled)

    @contextmanager
    def never_open(*args):
        pytest.fail("HTTP must not start after the DNS deadline")
        yield

    safe = SafeHTTP(opener=never_open)
    started = time.monotonic()
    with pytest.raises(SourceError) as error:
        safe.get_json(ROOT, Budget(safe, 1024))
    assert error.value.status_code == 413
    assert time.monotonic() - started < 0.1
