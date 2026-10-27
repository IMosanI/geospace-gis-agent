import copy
import json

import pytest
from fastapi.testclient import TestClient

from app import data, main
from app.json_values import finite_web_number
from app.store import Store, get_store

client = TestClient(main.app)


def feature(geometry, properties=None, feature_id=None):
    result = {"type": "Feature", "geometry": geometry, "properties": properties or {}}
    if feature_id is not None:
        result["id"] = feature_id
    return result


def point(x, y, properties=None, feature_id=None):
    return feature({"type": "Point", "coordinates": [x, y]}, properties, feature_id)


def collection(features):
    return {"type": "FeatureCollection", "features": features}


def imported(features, name="Synthetic facilities"):
    response = client.post("/v1/datasets", json={"name": name, "geojson": collection(features)})
    assert response.status_code == 201, response.text
    return response.json()


def query(dataset_id, **filters):
    response = client.post("/v1/runs", json={"tool_id": "vector.query", "input": {"dataset_id": dataset_id, **filters}})
    assert response.status_code == 201, response.text
    run = response.json()
    artifact_response = client.get("/v1/artifacts/" + run["artifact_id"])
    assert artifact_response.headers["content-type"] == "application/geo+json"
    return run, artifact_response.json()


def test_real_catalog_summary_and_original_feature_ids():
    features = [point(1, 2, {"名称": "Hospital", "capacity": 120, "nullable": None, "flag": True}, "original-1"),
                point(3, 4, {"名称": "School", "capacity": 5, "nullable": "value", "flag": False}, 17)]
    descriptor = imported(features)
    assert descriptor["feature_count"] == 2
    assert descriptor["geometry_types"] == ["Point"]
    assert descriptor["bbox"] == [1, 2, 3, 4]
    assert {f["name"]: f["type"] for f in descriptor["fields"]} == {"名称": "string", "capacity": "number", "nullable": "string", "flag": "boolean"}
    assert descriptor["version"].startswith("sha256:")
    assert descriptor["byte_size"] > 0
    assert client.get("/v1/datasets").json()["datasets"] == [descriptor]
    assert client.get("/v1/datasets/" + descriptor["id"]).json() == descriptor
    source = client.get("/v1/datasets/" + descriptor["id"] + "/features")
    assert source.headers["content-type"] == "application/geo+json"
    assert source.json() == collection(features)
    same = imported(features, "Another name")
    changed = imported(features + [point(0, 0)])
    assert same["id"] != descriptor["id"] and same["version"] == descriptor["version"]
    assert changed["version"] != descriptor["version"]
    response = client.post("/v1/runs", json={"tool_id": "data.describe", "input": {"dataset_id": descriptor["id"]}})
    assert response.status_code == 201
    artifact = client.get("/v1/artifacts/" + response.json()["artifact_id"])
    assert artifact.headers["content-type"] == "application/json"
    body = artifact.json()
    assert body["type"] == "DatasetSummary" and body["dataset"] == descriptor
    assert body["metadata"]["tool_version"] == "2.0.0"
    assert body["metadata"]["sources"] == [{"kind": "dataset", "id": descriptor["id"], "version": descriptor["version"]}]


def test_filters_do_not_coerce_booleans_numbers_or_strings_and_empty_is_success():
    descriptor = imported([point(0, 0, {"category": "Hospital", "capacity": 100}, "numeric"),
                           point(1, 1, {"category": "hospital wing", "capacity": "100"}, "string"),
                           point(2, 2, {"category": "school", "capacity": True}, "boolean"),
                           point(3, 3, {"category": None, "capacity": None}, "null"),
                           point(4, 4, {}, "missing")])
    expected = [(dict(field="capacity", operator="eq", value=100), ["numeric"]),
                (dict(field="capacity", operator="eq", value=True), ["boolean"]),
                (dict(field="capacity", operator="eq", value="100"), ["string"]),
                (dict(field="capacity", operator="eq", value=None), ["null"]),
                (dict(field="capacity", operator="gte", value=100), ["numeric"]),
                (dict(field="capacity", operator="lte", value=99), []),
                (dict(field="category", operator="contains", value="HOSPITAL"), ["numeric", "string"]),
                (dict(field="category", operator="eq", value="Hospital"), ["numeric"]),
                (dict(field="category", operator="eq", value="missing"), [])]
    for filters, ids in expected:
        run, artifact = query(descriptor["id"], **filters)
        assert run["status"] == "succeeded"
        assert [f["id"] for f in artifact["features"]] == ids
        assert {key: artifact["metadata"][key] for key in ("dataset_id", "total_count", "matched_count", "filters")} == {"dataset_id": descriptor["id"], "total_count": 5, "matched_count": len(ids), "filters": filters}
        assert artifact["metadata"]["source"] == {"kind": "dataset", "id": descriptor["id"]}
        assert artifact["metadata"]["tool_version"] == "2.1.0"
    assert len(query(descriptor["id"])[1]["features"]) == 5


def test_bbox_exact_intersection_includes_touching_excludes_envelope_false_positive():
    # This diagonal's envelope overlaps [0,8,1,9], but the actual line is far away.
    line = feature({"type": "LineString", "coordinates": [[0, 0], [10, 10]]}, {"category": "road"}, "diagonal")
    # A bbox wholly inside a polygon hole must not count as an intersection.
    donut = feature({"type": "Polygon", "coordinates": [
        [[20, 20], [30, 20], [30, 30], [20, 30], [20, 20]],
        [[22, 22], [22, 28], [28, 28], [28, 22], [22, 22]],
    ]}, {"category": "area"}, "donut")
    descriptor = imported([line, donut, point(1, 8, {"category": "hospital"}, "boundary")])
    result = query(descriptor["id"], bbox=[0, 8, 1, 9])[1]
    assert [f["id"] for f in result["features"]] == ["boundary"]
    assert query(descriptor["id"], bbox=[23, 23, 27, 27])[1]["features"] == []
    assert [f["id"] for f in query(descriptor["id"], bbox=[0, 8, 1, 9], field="category", operator="eq", value="hospital")[1]["features"]] == ["boundary"]
    assert [f["id"] for f in query(descriptor["id"], bbox=[0, 0, 1, 1])[1]["features"]] == ["diagonal"]


@pytest.mark.parametrize("filters", [
    {"field": "unknown", "operator": "eq", "value": 1},
    {"field": "capacity", "operator": "eq"}, {"field": "capacity", "value": 1},
    {"operator": "eq", "value": 1}, {"field": "capacity", "operator": "expression", "value": "1+1"},
    {"field": "capacity", "operator": "gte", "value": True},
    {"field": "capacity", "operator": "gte", "value": "100"},
    {"field": "capacity", "operator": "contains", "value": "1"},
    {"field": "name", "operator": "lte", "value": 100},
    {"field": "name", "operator": "contains", "value": 1},
    {"bbox": [1, 1, 0, 0]}, {"bbox": [-181, 0, 0, 1]}, {"bbox": [0, 0, 1, 91]},
    {"bbox": [False, 0, 1, 1]}, {"bbox": ["0", 0, 1, 1]}, {"expression": "capacity > 1"},
])
def test_invalid_query_conditions_are_clear_errors(filters):
    descriptor = imported([point(0, 0, {"capacity": 10, "name": "test"})])
    response = client.post("/v1/runs", json={"tool_id": "vector.query", "input": {"dataset_id": descriptor["id"], **filters}})
    assert response.status_code == 422, response.text
    assert response.json()["detail"]
    assert client.get("/v1/runs").json()["runs"] == []


@pytest.mark.parametrize("geometry", [
    None, {"type": "GeometryCollection", "geometries": []},
    {"type": "Point", "coordinates": []}, {"type": "Point", "coordinates": [181, 0]},
    {"type": "Point", "coordinates": [0, 91]}, {"type": "Point", "coordinates": [True, 0]},
    {"type": "Point", "coordinates": ["0", 0]},
    {"type": "LineString", "coordinates": [[0, 0]]},
    {"type": "LineString", "coordinates": [[0, 0], [0, 0]]},
    {"type": "MultiPoint", "coordinates": []},
    {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2]]]},
    {"type": "Polygon", "coordinates": [[[0, 0], [2, 2], [0, 2], [2, 0], [0, 0]]]},
    {"type": "Polygon", "coordinates": [
        [[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]], [[3, 3], [4, 3], [4, 4], [3, 3]],
    ]},
])
def test_invalid_geometries_and_topology_are_rejected(geometry):
    response = client.post("/v1/datasets", json={"name": "Invalid", "geojson": collection([feature(geometry)])})
    assert response.status_code == 422, response.text
    assert "feature 0" in str(response.json())
    assert client.get("/v1/datasets").json()["datasets"] == []


def test_all_supported_geometries_and_crs_constraints():
    geometries = [
        {"type": "Point", "coordinates": [0, 0, 10]},
        {"type": "MultiPoint", "coordinates": [[0, 0], [1, 1]]},
        {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
        {"type": "MultiLineString", "coordinates": [[[0, 0], [1, 1]]]},
        {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
        {"type": "MultiPolygon", "coordinates": [[[[0, 0], [1, 0], [1, 1], [0, 0]]]]},
    ]
    descriptor = imported([feature(g) for g in geometries])
    assert descriptor["geometry_types"] == sorted(data.GEOMETRY_TYPES)
    source = collection([point(0, 0)])
    source["bbox"] = [-100, -100, 100, 100]
    source["crs"] = {"type": "name", "properties": {"name": "EPSG:4326"}}
    response = client.post("/v1/datasets", json={"name": "Declared WGS84", "geojson": source})
    assert response.status_code == 201
    assert response.json()["bbox"] == [0, 0, 0, 0]
    for location in (source, source["features"][0], source["features"][0]["geometry"]):
        location["crs"] = {"type": "name", "properties": {"name": "EPSG:3857"}}
        response = client.post("/v1/datasets", json={"name": "Other CRS", "geojson": source})
        assert response.status_code == 422
        assert "convert" in str(response.json())
        location.pop("crs")


def test_empty_collection_is_valid_and_upload_limits(monkeypatch):
    descriptor = imported([])
    assert descriptor["bbox"] is None and descriptor["geometry_types"] == [] and descriptor["fields"] == []
    assert query(descriptor["id"])[1]["metadata"]["matched_count"] == 0
    monkeypatch.setattr(data, "MAX_FEATURES", 2)
    response = client.post("/v1/datasets", json={"name": "Too many", "geojson": collection([point(0, 0)] * 3)})
    assert response.status_code == 422 and "feature limit" in response.text
    monkeypatch.setattr(main, "MAX_DATASET_BYTES", 100)
    assert client.post("/v1/datasets", content=b" " * 101).status_code == 413
    # Deliberately omit Content-Length to exercise the streamed body limit.
    assert client.post("/v1/datasets", content=iter([b" " * 60, b" " * 60])).status_code == 413


def test_nonfinite_values_malformed_json_and_server_paths_are_rejected():
    for value in (float("nan"), float("inf")):
        source = collection([point(value, 0)])
        response = client.post("/v1/datasets", content=json.dumps({"name": "Bad", "geojson": source}))
        assert response.status_code == 422
    bad_property = collection([point(0, 0, {"value": float("nan")})])
    assert client.post("/v1/datasets", content=json.dumps({"name": "Bad property", "geojson": bad_property})).status_code == 422
    assert client.post("/v1/datasets", content=b"not json").status_code == 422
    assert client.post("/v1/datasets", json={"name": "Path", "path": "/etc/passwd"}).status_code == 422
    assert client.post("/v1/runs", content='{"tool_id":"vector.query","input":{"dataset_id":"x","bbox":[NaN,0,1,1]}}').status_code == 422


def test_persistence_across_new_store_instance_and_recent_run_limit(isolated_store):
    descriptor = imported([point(0, 0, {"capacity": 120}, "persist-me")])
    run, artifact = query(descriptor["id"], field="capacity", operator="gte", value=100)
    # New connections alone are not enough: reconstruct the store as a restarted server does.
    restarted = Store(isolated_store.path)
    main.app.dependency_overrides[get_store] = lambda: restarted
    assert client.get("/v1/datasets/" + descriptor["id"]).json() == descriptor
    assert client.get("/v1/datasets/" + descriptor["id"] + "/features").json()["features"][0]["id"] == "persist-me"
    assert client.get("/v1/runs/" + run["id"]).json() == run
    assert client.get("/v1/artifacts/" + run["artifact_id"]).json() == artifact
    assert client.get("/v1/runs").json()["runs"] == [run]
    for _ in range(51):
        query(descriptor["id"])
    runs = client.get("/v1/runs").json()["runs"]
    assert len(runs) == 50
    assert runs == sorted(runs, key=lambda r: r["created_at"], reverse=True)
    # The oldest run was only omitted from the listing; its ID still resolves.
    assert client.get("/v1/runs/" + run["id"]).status_code == 200


def test_unknown_datasets_return_404():
    for path in ("/v1/datasets/missing", "/v1/datasets/missing/features"):
        assert client.get(path).status_code == 404
    for tool_id in ("data.describe", "vector.query"):
        assert client.post("/v1/runs", json={"tool_id": tool_id, "input": {"dataset_id": "missing"}}).status_code == 404
    assert client.post("/v1/decisions/tool", json={"goal": "Describe it", "dataset_id": "missing"}).status_code == 404


@pytest.mark.parametrize("unsafe", [2**53, 2**53 + 1, -(2**53), 2**64 - 2, 2**64 - 1, 10**400,
                                    1e20, 1e300, 9007199254740992.0, -1e20])
@pytest.mark.parametrize("location", ["feature_id", "property", "nested_property", "foreign_member"])
def test_unsafe_integer_valued_numbers_rejected_everywhere_without_500(unsafe, location):
    source = collection([point(0, 0, {"capacity": 100}, "safe")])
    if location == "feature_id":
        source["features"][0]["id"] = unsafe
    elif location == "property":
        source["features"][0]["properties"]["capacity"] = unsafe
    elif location == "nested_property":
        source["features"][0]["properties"]["nested"] = {"values": [None, True, {"number": unsafe}]}
    else:
        source["vendor_data"] = {"nested": [unsafe]}
    response = client.post("/v1/datasets", json={"name": "Unsafe integer", "geojson": source})
    assert response.status_code == 422, response.text
    assert "safe range" in response.text and "string IDs" in response.text
    assert client.get("/v1/datasets").json()["datasets"] == []


@pytest.mark.parametrize("coordinates", [[10**400, 0], [0, -(10**400)], [0, 0, 10**400],
                                        [1e20, 0], [0, 1e300], [0, 0, 9007199254740992.0]])
def test_huge_coordinates_return_422_not_overflow(coordinates):
    source = collection([feature({"type": "Point", "coordinates": coordinates})])
    response = client.post("/v1/datasets", json={"name": "Huge coordinate", "geojson": source})
    assert response.status_code == 422
    assert "safe range" in response.text
    # Geometry validation is independently safe even without the collection guard.
    with pytest.raises(ValueError, match="finite numbers"):
        data.validate_geometry(source["features"][0]["geometry"])


@pytest.mark.parametrize("operator", ["eq", "gte", "lte"])
@pytest.mark.parametrize("value", [2**53, 2**64 - 1, 10**400, 1e20, 1e300, 9007199254740992.0])
def test_unsafe_numeric_query_values_return_422_not_overflow(operator, value):
    descriptor = imported([point(0, 0, {"capacity": 100})])
    response = client.post("/v1/runs", json={"tool_id": "vector.query", "input": {
        "dataset_id": descriptor["id"], "field": "capacity", "operator": operator, "value": value,
    }})
    assert response.status_code == 422, response.text
    assert "safe range" in response.text
    assert client.get("/v1/runs").json()["runs"] == []


def test_unsafe_integer_nested_query_or_bbox_rejected_before_float_conversion():
    descriptor = imported([point(0, 0, {"nested": {"values": [1]}, "capacity": 100})])
    for filters in ({"field": "nested", "operator": "eq", "value": {"values": [2**64 - 1]}},
                    {"field": "nested", "operator": "eq", "value": {"values": [1e20]}},
                    {"field": "nested", "operator": "eq", "value": {"values": [1e300]}},
                    {"field": "nested", "operator": "eq", "value": {"values": [9007199254740992.0]}},
                    {"bbox": [0, 0, 10**400, 1]},
                    {"bbox": [0, 0, 1e20, 1]},
                    {"bbox": [0, 0, 1e300, 1]},
                    {"bbox": [0, 0, 9007199254740992.0, 1]}):
        response = client.post("/v1/runs", json={"tool_id": "vector.query", "input": {
            "dataset_id": descriptor["id"], **filters,
        }})
        assert response.status_code == 422
        assert "safe range" in response.text


def test_safe_integer_boundaries_string_ids_and_floats_preserved_in_catalog_exports():
    features = [
        point(1.25, 2.5, {"positive": 2**53 - 1, "negative": -(2**53 - 1), "float": 1.25,
                           "nested": [True, None, {"big_string": str(2**64 - 1)}]}, 2**53 - 1),
        point(3, 4, {"positive": 10, "negative": -10, "float": 1e-100,
                     "safe_float": 9007199254740991.0}, str(2**64 - 2)),
        point(5, 6, {"positive": 20, "negative": -20, "float": -1.25,
                     "safe_float": -9007199254740991.0}, str(2**64 - 1)),
    ]
    descriptor = imported(features, "Safe numeric boundaries")
    assert client.get("/v1/datasets/" + descriptor["id"] + "/features").json() == collection(features)
    all_features = query(descriptor["id"])[1]["features"]
    assert all_features == features
    matching = query(descriptor["id"], field="positive", operator="eq", value=2**53 - 1)[1]
    assert matching["features"] == [features[0]]
    assert all_features[1]["id"] != all_features[2]["id"]
    assert query(descriptor["id"], field="safe_float", operator="eq", value=9007199254740991.0)[1]["features"] == [features[1]]
    assert query(descriptor["id"], field="safe_float", operator="lte", value=-9007199254740991.0)[1]["features"] == [features[2]]
    assert query(descriptor["id"], field="float", operator="eq", value=1.25)[1]["features"] == [features[0]]
    assert query(descriptor["id"], field="float", operator="eq", value=1e-100)[1]["features"] == [features[1]]


@pytest.mark.parametrize("value", [0, 2**53 - 1, -(2**53 - 1), 9007199254740991.0,
                                   -9007199254740991.0, 1.25, -1.25, 1e-100])
def test_safe_numbers_pass_direct_coordinate_query_guard(value):
    assert finite_web_number(value)


@pytest.mark.parametrize("value", [True, "1", 10**400, 1e20, 1e300, 9007199254740992.0,
                                   -1e20, float("nan"), float("inf"), -float("inf")])
def test_unsafe_numbers_fail_direct_coordinate_query_guard(value):
    assert not finite_web_number(value)


@pytest.mark.parametrize('operator,expected', [('gt',[120]),('gte',[100,120]),('lt',[80]),('lte',[80,100])])
def test_numeric_query_preserves_strict_threshold_semantics(operator,expected):
    source=imported([point(i,0,{'pupils':value}) for i,value in enumerate([80,100,120,True,'120',None])])
    _,result=query(source['id'],field='pupils',operator=operator,value=100)
    assert [f['properties']['pupils'] for f in result['features']]==expected


@pytest.mark.parametrize('operator',['gt','lt'])
@pytest.mark.parametrize('value',[True,'100',None])
def test_strict_comparison_rejects_non_numeric_threshold(operator,value):
    from app.schemas import QueryInput
    with pytest.raises(ValueError):QueryInput(dataset_id='x',field='pupils',operator=operator,value=value)
