"""Exercise real HTTP handlers, coordinate semantics and isolated volatile state."""
import math
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pyproj import Transformer

from app import workspace_api
from app.main import app
from app.map_links import MapLinks, MIN_SELECTION_SPAN
from app.transient_sessions import CLOSE_GRACE_SECONDS, MAX_LIVE_PER_PROJECT, MAX_SLOTS_PER_PROJECT, TTL_SECONDS
from app.workspace_models import ProjectCreate
from app.workspace_store import WorkspaceStore


@pytest.fixture
def links(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    clock = [10.]
    repo.map_links = MapLinks(lambda: clock[0])
    monkeypatch.setattr(workspace_api, "runner_for", lambda _: SimpleNamespace(repository=repo))
    project, other = [repo.create_project(ProjectCreate(name=n)).id for n in ("Poyang", "Separate scope")]
    return TestClient(app), repo, clock, project, other


def root(pid):
    return "/v1/projects/" + pid + "/map-links"


def update(*, crs="EPSG:4326", box=(115.5, 28.5, 117., 30.), **kw):
    return {"host": "qgis", "sequence": 1, "kind": "viewport", "view": {"crs": crs, "extent": list(box)}, **kw}


def test_publish_list_scope_without_changing_any_authoritative_state(links):
    client, repo, _, pid, foreign = links
    path = "/v1/projects/" + pid
    before = {suffix: client.get(path + suffix).json() for suffix in ("", "/context?detail=summary", "/context?detail=full", "/desktop-sessions")}
    assert client.get(root(pid)).json() == {"links": []}
    sid = str(uuid4())
    payload = update(host="geospace-web", crs="OGC:CRS84")
    post = client.post(root(pid) + "/" + sid, json=payload)
    assert post.status_code == 200, post.text
    record = post.json()
    assert set(record) == {"host", "sequence", "kind", "view", "wgs84_extent", "session_id", "updated_at"}
    assert {k: record[k] for k in payload} == payload
    assert record["wgs84_extent"] == payload["view"]["extent"]
    assert record["session_id"] == sid and record["updated_at"].endswith("+00:00")
    listed = client.get(root(pid))
    assert listed.headers["cache-control"] == "no-store"
    assert listed.json() == {"links": [record]}
    assert client.get(root(foreign)).json() == {"links": []}
    assert before == {suffix: client.get(path + suffix).json() for suffix in before}
    assert repo.list_tasks(pid) == [] and WorkspaceStore(repo.store).map_links.list(pid) == []
    # The same correlation key can be used in an unrelated project and in phase 1's
    # voluntary metadata session without affecting this project or this publisher.
    assert client.post(root(foreign) + "/" + sid, json=update(host="arcgis-pro")).status_code == 200
    assert client.post(root(foreign) + "/" + sid + "/close", json={}).status_code == 200
    assert client.post(path + "/desktop-sessions/" + sid, json={"host":"qgis", "host_version":"3.40", "sequence":1}).status_code == 200
    assert client.post(path + "/desktop-sessions/" + sid + "/close", json={}).status_code == 200
    assert client.get(root(pid)).json() == {"links": [record]}
    unknown = root(str(uuid4()))
    assert [client.get(unknown).status_code, client.post(unknown + "/" + sid, json=payload).status_code,
            client.post(unknown + "/" + sid + "/close", json={}).status_code] == [404, 404, 404]


def test_mercator_from_independent_formula_and_longitude_first(links):
    client, _, _, pid, _ = links
    radius = 6378137.0
    def point(lon, lat):
        return radius * math.radians(lon), radius * math.asinh(math.tan(math.radians(lat)))
    extent = [*point(115.5, 28.5), *point(117, 30)]
    path = root(pid) + "/" + str(uuid4())
    record = client.post(path, json=update(host="arcgis-pro", crs="EPSG:3857", box=extent)).json()
    assert record["view"]["extent"] == extent
    assert record["wgs84_extent"] == pytest.approx([115.5, 28.5, 117, 30], abs=1e-8)
    parity = client.post(root(pid) + "/" + str(uuid4()), json=update(host="geospace-web")).json()
    assert parity["wgs84_extent"] == pytest.approx(record["wgs84_extent"], abs=1e-8)


def test_utm_nonlinear_edges_not_just_two_or_four_corners(links):
    client, _, _, pid, _ = links
    box = (360000., 2900000., 640000., 3200000.)
    west, south, east, north = box
    tx = Transformer.from_crs(32650, "OGC:CRS84", always_xy=True)
    # Dense point-sampling reference rather than another call to transform_bounds.
    pairs = []
    for i in range(101):
        x, y = west + (east - west)*i/100, south + (north - south)*i/100
        pairs.extend([(x, south), (east, y), (x, north), (west, y)])
    xx, yy = tx.transform(*zip(*pairs))
    reference = min(xx), min(yy), max(xx), max(yy)
    assert reference[3] > max(tx.transform(x, north)[1] for x in (west, east)) + .001
    payload = update(crs="EPSG:32650", box=box)
    record = client.post(root(pid) + "/" + str(uuid4()), json=payload)
    assert record.status_code == 200, record.text
    assert record.json()["wgs84_extent"] == pytest.approx(reference, abs=1e-8)


@pytest.mark.parametrize("crs,box", [
    ("EPSG:4326", (115, 29, 115, 29)), ("EPSG:4326", (-180, -90, -180, -90)),
    ("OGC:CRS84", (180, 90, 180, 90)), ("EPSG:4326", (115, 29, 116, 29)),
    ("EPSG:32650", (500000, 3000000, 500000, 3000000)), ("EPSG:4326", (115, 29, 115.00001, 29.00001)),
])
def test_point_line_and_tiny_selection_have_bounded_display_envelope(links, crs, box):
    client, _, _, pid, _ = links
    payload = update(crs=crs, box=box, kind="selection", selection_count=2)
    response = client.post(root(pid) + "/" + str(uuid4()), json=payload)
    assert response.status_code == 200, response.text
    record = response.json()
    w, s, e, n = record["wgs84_extent"]
    assert -180 <= w < e <= 180 and -90 <= s < n <= 90
    assert min(e-w, n-s) + 1e-12 >= MIN_SELECTION_SPAN
    assert record["view"] == payload["view"] and record["selection_count"] == 2
    original = Transformer.from_crs(crs, "OGC:CRS84", always_xy=True).transform(box[0], box[1])
    assert w-1e-10 <= original[0] <= e+1e-10 and s-1e-10 <= original[1] <= n+1e-10


@pytest.mark.parametrize("box,kind", [
    ((500000,43000000,503000,43100000), "viewport"),
    ((500000,43000000,500000,43000000), "selection"),
])
def test_utm_periodicity_cannot_disguise_invalid_northing_as_local_geography(links, box, kind):
    client, _, _, pid, _ = links
    tx = Transformer.from_crs(32650, "OGC:CRS84", always_xy=True, force_over=True)
    lon, lat = tx.transform(*box[:2], errcheck=True)
    # These invalid grid coordinates look entirely plausible after an inverse
    # transformation or a simple area-of-use check. Only the source roundtrip fails.
    assert 114 < lon < 120 and 0 < lat < 84
    path = root(pid) + "/" + str(uuid4())
    payload = update(crs="EPSG:32650", box=box, kind=kind)
    if kind == "selection":
        payload["selection_count"] = 1
    response = client.post(path, json=payload)
    assert response.status_code == 422 and "projection branch" in response.json()["detail"]
    assert client.get(root(pid)).json() == {"links":[]}


@pytest.mark.parametrize("code,lon,lat", [
    ("EPSG:32650", 114., 0.),   # exact west and south edges of the declared UTM area
    ("EPSG:2263", -73.9857, 40.7484),  # New York Long Island (US survey feet)
    ("EPSG:3413", -45., 80.),   # valid polar stereographic patch, not across the pole
])
def test_source_roundtrip_preserves_valid_boundaries_and_non_metre_units(links, code, lon, lat):
    client, _, _, pid, _ = links
    x, y = Transformer.from_crs("OGC:CRS84", code, always_xy=True, allow_ballpark=False).transform(lon, lat, errcheck=True)
    p = update(crs=code, box=(x,y,x,y), kind="selection", selection_count=1)
    response = client.post(root(pid) + "/" + str(uuid4()), json=p)
    assert response.status_code == 200, response.text
    w,s,e,n = response.json()["wgs84_extent"]
    assert w <= lon <= e and s <= lat <= n
    if code == "EPSG:2263":
        # A true viewport (not just a padded point) uses US survey feet too.
        p = update(crs=code, box=(x, y, x+1000, y+1000), sequence=1)
        response = client.post(root(pid) + "/" + str(uuid4()), json=p)
        assert response.status_code == 200, response.text
        w,s,e,n = response.json()["wgs84_extent"]
        assert .003 < e-w < .004 and .002 < n-s < .003


def test_order_close_expiry_capacity_boundaries(links):
    client, _, clock, pid, _ = links
    base = root(pid)
    path = base + "/" + str(uuid4())
    first = client.post(path, json=update()).json()
    clock[0] += 10
    assert client.post(path, json=update()).json() == first
    assert client.post(path, json=update(host="arcgis-pro", sequence=2)).status_code == 409
    assert client.post(path, json=update(box=(10, 20, 11, 21))).status_code == 409
    clock[0] += TTL_SECONDS - 10  # retry did NOT extend lifetime
    assert client.get(base).json() == {"links": []}
    assert client.post(path, json=update(sequence=2)).status_code == 409
    clock[0] += CLOSE_GRACE_SECONDS
    assert client.post(path, json=update()).status_code == 200
    assert client.post(path, json=update(sequence=3, kind="selection", selection_count=1)).status_code == 200
    assert client.post(path, json=update(sequence=2)).status_code == 409
    assert client.get(base).json()["links"][0]["sequence"] == 3
    assert client.post(path + "/close", json={}).json() == {"closed": True}
    assert client.post(path + "/close", json={}).json() == {"closed": True}
    assert client.post(path, json=update(sequence=4)).status_code == 409
    keys = [base + "/" + str(uuid4()) for _ in range(MAX_SLOTS_PER_PROJECT)]
    for key in keys[:MAX_LIVE_PER_PROJECT]:
        assert client.post(key, json=update()).status_code == 200
    assert client.post(keys[MAX_LIVE_PER_PROJECT], json=update()).status_code == 429
    for key in keys[:-1]:
        assert client.post(key + "/close", json={}).status_code == 200
    assert client.post(keys[-1] + "/close", json={}).status_code == 429
    assert client.post(keys[MAX_LIVE_PER_PROJECT], json=update()).status_code == 409  # close before first publish


def test_fail_closed_on_invalid_bodies_crs_wrap_and_outside(links):
    client, _, _, pid, _ = links
    path = root(pid) + "/" + str(uuid4())
    invalid = [
        update(box=(-90, 0, 90, 10)), update(box=(-179, 10, 179, 15)), update(selection_count=None),
        update(box=(170, 20, -170, 21)), update(box=(-181, -10, -179, 10)),
        update(box=(115, 95, 116, 96)), update(box=(0, 1, 0, 2)),
        update(crs="EPSG:3857", box=(21e6, 0, 22e6, 1)),
        update(crs="EPSG:3857", box=(-21e6, 0, 22e6, 1)),
        update(crs="EPSG:3857", box=(0, 21e6, 1, 22e6)),
        update(crs="EPSG:32660", box=(500000, 1000, 900000, 2000)),
        update(crs="EPSG:32650", box=(1e6, 1000, 1.5e6, 2000)),
        update(crs="EPSG:3413", box=(-10000,-10000,10000,10000)),
        update(crs="EPSG:999999"), update(crs="EPSG:4978"), update(crs="EPSG:4979"),
        update(crs="https://secret.invalid/WKT"), update(sequence=True), update(sequence=0),
        update(sequence=2**53), update(kind="selection"), update(kind="selection", selection_count=False),
        update(kind="selection", selection_count=0), update(selection_count=1), update(host="other"),
        update(view={"crs":"EPSG:4326", "extent":[True,0,1,2]}),
        update(view={"crs":"EPSG:4326", "extent":["1",0,1,2]}),
        update(kind="selection", selection_count=2, features=[{"properties":{"secret":"never_echo"}}]),
        update(view={"crs":"EPSG:4326","extent":[1.,0.,2.,2.],"feature_ids":["never_echo"]}),
    ]
    for payload in invalid:
        response = client.post(path, json=payload)
        assert response.status_code == 422, (payload, response.text)
        assert "never_echo" not in response.text and "secret.invalid" not in response.text
    assert client.post(path, content='{"view":{"extent":[NaN,0,1,1]}}', headers={"Content-Type":"application/json"}).status_code == 422
    assert client.post(path, content=b" "*4097).status_code == 413
    assert client.post(path, content=iter([b" "*1910, b" "*2190]), headers={"Content-Type":"application/json"}).status_code == 413
    assert client.post(path + "/close", json={"attributes": ["never_echo"]}).status_code == 422
    assert client.post(path + "/close", content=b" "*513).status_code == 413
    for sid in ("not-a-uuid", "34864b9c-d3ba-17b0-9408-642f4d91d62e", "34864B9C-D3BA-47B0-9408-642F4D91D62E"):
        assert client.post(root(pid) + "/" + sid, json=update()).status_code == 422
    assert client.get(root(pid) + "?selection=secret").status_code == 422
    assert client.get(root(pid)).json() == {"links":[]}


def test_schema_documents_strict_publish_and_list_contract(links):
    client, _, _, _, _ = links
    spec = client.get("/openapi.json").json()
    path = "/v1/projects/{project_id}/map-links"
    assert set(spec["paths"][path]) == {"get"}
    post = spec["paths"][path + "/{session_id}"]["post"]
    ref = post["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    contract = spec["components"]["schemas"][ref.rsplit("/", 1)[1]]
    assert contract["additionalProperties"] is False
    assert set(contract["required"]) == {"host", "sequence", "kind", "view"}
    assert "wgs84_extent" not in contract["properties"]
