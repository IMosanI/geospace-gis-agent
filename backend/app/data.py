"""Restricted RFC 7946 ingestion and exact vector filtering, without expressions."""

import hashlib
import json
import os
from datetime import datetime, timezone
from uuid import uuid4

from shapely.errors import GEOSException
from shapely.geometry import box, shape
from shapely.validation import explain_validity

from .json_values import finite_web_number, validate_web_json_numbers
from .schemas import DatasetDescriptor, DatasetField, QueryInput

MAX_DATASET_BYTES = int(os.environ.get("GEOSPACE_MAX_DATASET_BYTES", 64 * 1024 * 1024))
MAX_FEATURES = int(os.environ.get("GEOSPACE_MAX_FEATURES", 10_000))
GEOMETRY_TYPES = {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"}
WGS84_NAMES = {"EPSG:4326", "OGC:CRS84", "urn:ogc:def:crs:OGC:1.3:CRS84", "urn:ogc:def:crs:EPSG::4326"}


def check_crs(value: dict):
    if "crs" in value:
        crs = value["crs"]
        if not isinstance(crs, dict) or crs.get("type") != "name" or not isinstance(crs.get("properties"), dict) or crs["properties"].get("name") not in WGS84_NAMES:
            raise ValueError("only WGS84 longitude/latitude is supported; convert other CRS before importing")


def position(value):
    if not isinstance(value, list) or len(value) not in (2, 3):
        raise ValueError("positions must contain longitude, latitude and optional altitude")
    if any(not finite_web_number(x) for x in value):
        raise ValueError("coordinates must be finite numbers with integers in the Web safe range")
    if not (-180 <= value[0] <= 180 and -90 <= value[1] <= 90):
        raise ValueError("coordinates must be WGS84 longitude/latitude within [-180,180] and [-90,90]")


def positions(value, minimum=1, ring=False):
    if not isinstance(value, list) or len(value) < minimum:
        raise ValueError(f"coordinate sequence must contain at least {minimum} positions")
    for item in value:
        position(item)
    if len({len(item) for item in value}) != 1:
        raise ValueError("positions in one sequence must have consistent dimensions")
    if ring and value[0] != value[-1]:
        raise ValueError("polygon rings must be explicitly closed")


def polygon(value):
    if not isinstance(value, list) or not value:
        raise ValueError("polygon must contain at least one ring")
    for ring in value:
        positions(ring, minimum=4, ring=True)


def valid_vertical_geometry(geom):
    """Validate a vertical line/face in its own plane when XY collapses to a line or point."""
    if not geom.has_z or geom.geom_type not in ('LineString', 'MultiLineString', 'Polygon', 'MultiPolygon'):
        return False
    if geom.convex_hull.geom_type not in ('Point', 'LineString'):
        return False
    import shapely
    west, south, east, north = geom.bounds
    horizontal = 0 if east - west >= north - south else 1

    def vertical_plane(coords):
        # Preserve the array shape while projecting the original Z onto Y.
        return coords[:, [horizontal, 2, 2]]

    return shapely.transform(geom, vertical_plane, include_z=True).is_valid


def validate_geometry(geometry: dict, *, allow_vertical=False):
    if not isinstance(geometry, dict) or geometry.get("type") not in GEOMETRY_TYPES:
        raise ValueError("geometry must be a non-null supported Point, MultiPoint, LineString, MultiLineString, Polygon or MultiPolygon")
    check_crs(geometry)
    kind, coords = geometry["type"], geometry.get("coordinates")
    if kind == "Point":
        position(coords)
    elif kind == "MultiPoint":
        positions(coords)
    elif kind == "LineString":
        positions(coords, minimum=2)
    elif kind == "Polygon":
        polygon(coords)
    else:
        if not isinstance(coords, list) or not coords:
            raise ValueError("multi geometries must contain at least one component")
        for component in coords:
            if kind == "MultiLineString":
                positions(component, minimum=2)
            else:
                polygon(component)
    try:
        result = shape(geometry)
    except (ValueError, TypeError, IndexError, GEOSException) as error:
        raise ValueError("malformed geometry coordinates") from error
    if result.is_empty or not (result.is_valid or allow_vertical and valid_vertical_geometry(result)):
        raise ValueError("empty or invalid geometry topology: " + explain_validity(result))
    return result


def value_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    return "mixed"


def describe_collection(name: str, collection: dict) -> DatasetDescriptor:
    if collection.get("type") != "FeatureCollection" or not isinstance(collection.get("features"), list):
        raise ValueError("geojson must be a FeatureCollection with a features array")
    check_crs(collection)
    features = collection["features"]
    if len(features) > MAX_FEATURES:
        raise ValueError(f"dataset exceeds the {MAX_FEATURES} feature limit")
    validate_web_json_numbers(collection)
    try:
        encoded = json.dumps(collection, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ValueError("GeoJSON must contain finite JSON values") from error
    if len(encoded) > MAX_DATASET_BYTES:
        raise ValueError(f"dataset exceeds the {MAX_DATASET_BYTES} byte limit")
    field_types, geometry_types, bounds = {}, set(), []
    for index, feature in enumerate(features):
        try:
            if not isinstance(feature, dict) or feature.get("type") != "Feature":
                raise ValueError("each item must be a Feature")
            check_crs(feature)
            if "properties" not in feature or (feature["properties"] is not None and not isinstance(feature["properties"], dict)):
                raise ValueError("Feature properties must be an object or null")
            if "id" in feature and (isinstance(feature["id"], bool) or not isinstance(feature["id"], (str, int, float))):
                raise ValueError("Feature ID must be a string or number")
            geom = validate_geometry(feature.get("geometry"), allow_vertical=True)
            bounds.append(geom.bounds)
            geometry_types.add(geom.geom_type)
            for field, value in (feature["properties"] or {}).items():
                field_types.setdefault(field, set()).add(value_type(value))
        except ValueError as error:
            raise ValueError(f"feature {index}: {error}") from error
    fields = []
    for field, types in field_types.items():
        # A nullable numeric/string column remains useful as that type.
        non_null = types - {"null"}
        kind = next(iter(non_null)) if len(non_null) == 1 else "mixed" if non_null else "null"
        fields.append(DatasetField(name=field, type=kind))
    bbox = (min(x[0] for x in bounds), min(x[1] for x in bounds), max(x[2] for x in bounds), max(x[3] for x in bounds)) if bounds else None
    return DatasetDescriptor(id=str(uuid4()), name=name.strip(), version="sha256:" + hashlib.sha256(encoded).hexdigest(),
                             feature_count=len(features), geometry_types=sorted(geometry_types), fields=fields,
                             bbox=bbox, byte_size=len(encoded), created_at=datetime.now(timezone.utc))


def typed_equal(left, right):
    if value_type(left) != value_type(right):
        return False
    if isinstance(left, list) or isinstance(right, list):
        return isinstance(left, list) and isinstance(right, list) and len(left) == len(right) and all(typed_equal(x, y) for x, y in zip(left, right))
    if isinstance(left, dict) or isinstance(right, dict):
        return isinstance(left, dict) and isinstance(right, dict) and left.keys() == right.keys() and all(typed_equal(left[key], right[key]) for key in left)
    return left == right


def query_collection(descriptor: DatasetDescriptor, collection: dict, query: QueryInput) -> dict:
    if query.field is not None:
        if query.field not in {field.name for field in descriptor.fields}:
            raise ValueError(f"unknown field: {query.field}")
        actual_types = {value_type(feature["properties"][query.field]) for feature in collection["features"] if feature["properties"] and query.field in feature["properties"]}
        required = "number" if query.operator in ("gt", "gte", "lt", "lte") else "string" if query.operator == "contains" else None
        if required and required not in actual_types:
            raise ValueError(f"{query.operator} requires a field containing {required} values")
    region = box(*query.bbox) if query.bbox else None
    matches = []
    for feature in collection["features"]:
        if region is not None and not shape(feature["geometry"]).intersects(region):
            continue
        if query.field is not None:
            props = feature["properties"] or {}
            if query.field not in props:
                continue
            value = props[query.field]
            if query.operator == "eq":
                matched = typed_equal(value, query.value)
            elif query.operator == "contains":
                matched = isinstance(value, str) and query.value.casefold() in value.casefold()
            elif query.operator == "gt":
                matched = value_type(value) == "number" and value > query.value
            elif query.operator == "lt":
                matched = value_type(value) == "number" and value < query.value
            elif query.operator == "gte":
                matched = value_type(value) == "number" and value >= query.value
            else:
                matched = value_type(value) == "number" and value <= query.value
            if not matched:
                continue
        matches.append(feature)
    filters = query.model_dump(mode="json", exclude_none=True, exclude={"dataset_id", "source", "value"})
    if query.field is not None:
        filters["value"] = query.value
    return {"type": "FeatureCollection", "features": matches, "metadata": {
        "dataset_id": descriptor.id, "total_count": descriptor.feature_count, "matched_count": len(matches), "filters": filters,
    }}
