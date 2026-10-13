"""Geometry, dimensionality, provenance and compile-only contracts."""
from copy import deepcopy

import pytest
from pydantic import ValidationError
from shapely.geometry import box, mapping, shape

from app.builtin_modules.vector_operations import (
    DifferenceInput, UnaryInput, calculate, definitions, preflight,
)
from app.data import describe_collection
from app.registry import SourceState, get_registration


def feature(geometry, identifier=42, properties=None):
    return {"type": "Feature", "id": identifier, "geometry": geometry,
            "properties": {"nested": {"values": [None, True, "x"]}} if properties is None else properties}


def collection(*features):
    return {"type": "FeatureCollection", "features": list(features)}


def polygon(west=0, south=0, east=4, north=4):
    import json
    return json.loads(json.dumps(mapping(box(west, south, east, north))))


def state(body):
    return SourceState(describe_collection("test", body), body)


def test_registration_and_strict_inputs():
    for registration in definitions():
        assert get_registration(registration.spec.id).spec.version == "1.0.0"
        assert registration.reference_slots == (("source", "mask") if registration.spec.id.endswith("difference") else ("source",))
    with pytest.raises(ValidationError):
        UnaryInput.model_validate({"source": {"kind": "dataset", "id": "s"}, "unknown": True})
    with pytest.raises(ValidationError):
        DifferenceInput.model_validate({"source": {"kind": "dataset", "id": "s"}})


@pytest.mark.parametrize("operation", ["centroid", "convex_hull", "envelope", "explode", "dissolve", "difference"])
def test_empty_results_metadata(operation):
    output = calculate(operation, collection(), collection() if operation == "difference" else None)
    assert output["features"] == []
    assert output["metadata"] == {"source_count": 0, "matched_count": 0, "output_crs": "EPSG:4326",
                                  "calculation_crs": "EPSG:4326", "operation": operation,
                                  **({"mask_count": 0, "mask_dissolved": True} if operation == "difference" else {})}


def test_centroid_preserves_full_attributes_and_id_without_mutation():
    source = collection(feature(polygon()))
    original = deepcopy(source)
    result = calculate("centroid", source)["features"][0]
    assert result["geometry"] == {"type": "Point", "coordinates": [2, 2]}
    assert result["properties"] == source["features"][0]["properties"]
    assert result["id"] == 42
    assert result["provenance"] == {"source_index": 0, "source_id": 42}
    assert source == original


def test_hull_and_envelope_are_global():
    source = collection(feature({"type": "MultiPoint", "coordinates": [[0, 0], [2, 0], [1, 2]]}),
                        feature({"type": "Point", "coordinates": [4, 1]}, "b"))
    for operation in ("convex_hull", "envelope"):
        result = calculate(operation, source)["features"]
        assert len(result) == 1
        assert shape(result[0]["geometry"]).bounds == (0, 0, 4, 2)
        assert result[0]["properties"] is None
        assert result[0]["provenance"] == {"source_indices": [0, 1]}


@pytest.mark.parametrize("operation", ["convex_hull", "envelope"])
def test_degenerate_global_geometry_rejected_in_handler_and_preflight(operation):
    source = collection(feature({"type": "MultiPoint", "coordinates": [[0, 0], [1, 0], [2, 0]]}))
    with pytest.raises(ValueError):
        calculate(operation, source)
    with pytest.raises(ValueError):
        preflight(operation, None, {"source": state(source)})


def test_explode_parts_and_holes():
    outer = polygon()["coordinates"][0]
    hole = polygon(1, 1, 2, 2)["coordinates"][0]
    source = collection(feature({"type": "MultiPolygon", "coordinates": [[outer, hole], polygon(5, 0, 6, 1)["coordinates"]]}),
                        feature({"type": "MultiPoint", "coordinates": [[0, 0], [1, 1]]}, "points"),
                        feature({"type": "MultiLineString", "coordinates": [[[0, 0], [1, 1]], [[2, 2], [3, 3]]]}, "lines"),
                        feature({"type": "Point", "coordinates": [7, 7]}, "single"))
    result = calculate("explode", source)["features"]
    assert len(result) == 7
    assert len(result[0]["geometry"]["coordinates"]) == 2
    assert result[0]["provenance"] == {"source_index": 0, "source_id": 42, "split_index": 0, "split_count": 2}
    assert result[-1]["provenance"]["split_count"] == 1
    assert all(item["properties"] == source["features"][0]["properties"] for item in result)


def test_dissolve_and_difference_preserve_holes_and_dissolve_overlapping_masks():
    source = collection(feature(polygon()), feature(polygon(5, 0, 6, 1), "other"))
    masks = collection(feature(polygon(1, 1, 2, 2)), feature(polygon(1, 1, 2, 2)))
    result = calculate("difference", source, masks)
    assert len(result["features"]) == 2
    assert shape(result["features"][0]["geometry"]).area == 15
    assert len(result["features"][0]["geometry"]["coordinates"]) == 2
    assert result["features"][0]["id"] == 42
    dissolved = calculate("dissolve", collection(*result["features"]))["features"][0]
    assert shape(dissolved["geometry"]).area == 16
    assert dissolved["properties"] is None
    assert calculate("difference", source, collection(feature(polygon(-1, -1, 7, 7))))["features"] == []
    assert shape(calculate("difference", source, collection())["features"][0]["geometry"]).equals(shape(source["features"][0]["geometry"]))


@pytest.mark.parametrize("operation", ["centroid", "convex_hull", "envelope", "explode", "dissolve", "difference"])
def test_altitude_rejected_in_handler_and_preflight(operation):
    geometry = polygon()
    for ring in geometry["coordinates"]:
        for coordinate in ring:
            coordinate.append(3)
    source = collection(feature(geometry))
    sources = {"source": state(source), "mask": state(collection())}
    with pytest.raises(ValueError, match="2D"):
        calculate(operation, source, collection() if operation == "difference" else None)
    with pytest.raises(ValueError, match="2D"):
        preflight(operation, None, sources)


def test_polygon_type_validation_even_when_source_empty():
    point = collection(feature({"type": "Point", "coordinates": [0, 0]}))
    with pytest.raises(ValueError, match="Polygon"):
        calculate("dissolve", point)
    with pytest.raises(ValueError, match="Polygon"):
        calculate("difference", collection(), point)
    with pytest.raises(ValueError, match="Polygon"):
        preflight("difference", None, {"source": state(collection()), "mask": state(point)})


def test_difference_3d_mask_rejected_even_with_empty_source():
    geometry = polygon()
    for position in geometry["coordinates"][0]:
        position.append(1)
    mask = collection(feature(geometry))
    with pytest.raises(ValueError, match="2D"):
        calculate("difference", collection(), mask)
    with pytest.raises(ValueError, match="2D"):
        preflight("difference", None, {"source": state(collection()), "mask": state(mask)})


def test_explode_output_budget_is_enforced(monkeypatch):
    monkeypatch.setattr("app.builtin_modules.vector_operations.MAX_FEATURES", 1)
    source = collection(feature({"type": "MultiPoint", "coordinates": [[0, 0], [1, 1]]}))
    with pytest.raises(ValueError, match="feature limit"):
        calculate("explode", source)


def test_descriptor_preflight_does_not_execute_and_preserves_field_contract(monkeypatch):
    source = state(collection(feature(polygon())))
    source = SourceState(source.descriptor, fields_known=False)
    monkeypatch.setattr("app.builtin_modules.vector_operations.global_geometry", lambda *args: pytest.fail("descriptor preflight executed geometry"))
    for operation in ("centroid", "explode", "difference", "convex_hull", "envelope", "dissolve"):
        result = preflight(operation, None, {"source": source, "mask": source})
        if operation in {"convex_hull", "envelope", "dissolve"}:
            assert result.fields_known and result.descriptor.fields == []
        else:
            assert not result.fields_known and result.descriptor.fields == source.descriptor.fields


def test_polygon_eligibility():
    point = state(collection(feature({"type": "Point", "coordinates": [0, 0]}))).descriptor
    polygons = state(collection(feature(polygon()))).descriptor
    registrations = {item.spec.id: item for item in definitions()}
    assert not registrations["vector.dissolve"].eligibility(point, None)
    assert registrations["vector.dissolve"].eligibility(polygons, None)
    assert not registrations["vector.difference"].eligibility(polygons, point)
    assert not registrations["vector.difference"].eligibility(point, polygons)
    assert registrations["vector.difference"].eligibility(polygons, polygons)


def test_real_dispatch_dataset_and_artifact_chain(isolated_store):
    from app.registry import dispatch
    from app.schemas import GeoContext
    body = collection(feature(polygon()))
    descriptor = describe_collection("Synthetic operations", body)
    isolated_store.save_dataset(descriptor, body)
    reference = {"kind": "dataset", "id": descriptor.id}
    for operation in ("centroid", "convex_hull", "envelope", "explode", "dissolve", "difference"):
        data = {"source": reference, **({"mask": reference} if operation == "difference" else {})}
        run = dispatch("vector." + operation, data, isolated_store, GeoContext())
        assert run.status == "succeeded" and run.tool_version == "1.0.0"
        output, media = isolated_store.get_artifact(run.artifact_id)
        assert media == "application/geo+json"
        assert output["metadata"]["sources"] == run.sources
        assert run.sources[0]["id"] == descriptor.id
        if operation == "explode":
            artifact_reference = {"kind": "artifact", "id": run.artifact_id}
            downstream = dispatch("vector.centroid", {"source": artifact_reference}, isolated_store, GeoContext())
            assert downstream.sources[0]["kind"] == "artifact"
            assert isolated_store.get_artifact(downstream.artifact_id)[0]["features"][0]["id"] == 42


def test_workflow_reuses_operation_contracts():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        source = client.post("/v1/datasets", json={"name": "Synthetic chain", "geojson": collection(feature(polygon()))})
        assert source.status_code == 201
        graph = {"schema_version": "1.0.0", "name": "Vector operation chain", "nodes": [
            {"id": "explode", "tool_id": "vector.explode", "input": {"source": {"kind": "dataset", "id": source.json()["id"]}}},
            {"id": "centroid", "tool_id": "vector.centroid", "input": {"source": {"node_id": "explode"}}}],
            "output_node_id": "centroid"}
        response = client.post("/v1/workflows", json=graph)
        assert response.status_code == 201, response.text
        assert response.json()["status"] == "succeeded"
        output = client.get("/v1/artifacts/" + response.json()["final_artifact_id"]).json()
        assert output["features"][0]["geometry"]["type"] == "Point"
        assert output["features"][0]["properties"] == feature(polygon())["properties"]
