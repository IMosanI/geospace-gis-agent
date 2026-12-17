"""GIS calculations with an explicit metric projection and WGS84 output."""

from math import cos, radians

from pyproj import CRS, Transformer
from shapely.geometry import Point, mapping
from .coordinates import transform

from .schemas import BufferInput


def create_point_buffer(data: BufferInput) -> dict:
    lon, lat = data.geometry.coordinates if data.geometry else data.coordinate
    distance_m = data.distance * (1000 if data.unit == "km" else 1)

    # An azimuthal equidistant CRS centred on the input point makes radial
    # distances from that point meaningful in metres, even at high latitudes.
    local_crs = CRS.from_proj4(
        f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m +no_defs"
    )
    to_wgs84 = Transformer.from_crs(local_crs, "EPSG:4326", always_xy=True)
    metric_polygon = Point(0, 0).buffer(distance_m, quad_segs=32)
    polygon = transform(to_wgs84.transform, metric_polygon)

    return {
        "type": "Feature",
        "geometry": mapping(polygon),
        "properties": {
            "tool_id": "vector.buffer",
            "center": [lon, lat],
            "distance_m": distance_m,
            "source_crs": "EPSG:4326",
            "output_crs": "EPSG:4326",
            "calculation_crs": "local azimuthal equidistant",
            "area_m2": metric_polygon.area,
        },
    }


# Output resources are checked before an artifact is persisted. These limits also
# cover coordinate-heavy polygons, not just feature counts.
MAX_BUFFER_FEATURES = 1000


def _coordinates(value):
    if isinstance(value, (list, tuple)) and value and isinstance(value[0], (int, float)):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _coordinates(item)


def regional_crs(collection: dict, distance_m: float, *, batch_dissolve=False) -> CRS | None:
    """Validate the regional UTM restriction independently of execution."""
    from math import floor
    from .data import validate_geometry
    features = collection["features"]
    if not batch_dissolve and len(features) > MAX_BUFFER_FEATURES:
        raise ValueError(f"输入 {len(features)} 个要素，超过单批上限 {MAX_BUFFER_FEATURES} 个。请先按属性过滤、分批处理，或使用内置融合缓冲。")
    if not features:
        return None
    points = []
    for feature in features:
        validate_geometry(feature["geometry"])
        points.extend(_coordinates(feature["geometry"]["coordinates"]))
    lons, lats = [p[0] for p in points], [p[1] for p in points]
    west, east, south, north = min(lons), max(lons), min(lats), max(lats)
    if south < -80 or north > 84:
        raise ValueError("data buffer requires source latitudes in the UTM range [-80,84]")
    if east - west > 5 or north - south > 5:
        raise ValueError("data buffer source extent must span at most 5 degrees")
    zones = {min(60, floor((lon + 180) / 6) + 1) for lon in lons}
    if len(zones) != 1:
        raise ValueError("data buffer sources must occupy one UTM zone")
    if south < 0 <= north:
        raise ValueError("data buffer sources must occupy one hemisphere")
    furthest_lat = max(abs(south), abs(north)) + distance_m / 110_000
    if furthest_lat >= 90:
        raise ValueError("buffer may reach a pole")
    lon_span = distance_m / (110_000 * cos(radians(furthest_lat)))
    if west - lon_span <= -180 or east + lon_span >= 180:
        raise ValueError("buffer may cross the antimeridian")
    center_lon = (west + east) / 2
    zone = min(60, floor((center_lon + 180) / 6) + 1)
    return CRS.from_epsg((32600 if south >= 0 else 32700) + zone)


def checked_collection(collection: dict) -> dict:
    """Validate output topology, finite coordinates and bounded JSON resources."""
    import json
    from .data import describe_collection
    # Shapely mappings contain tuples; JSON-normalize before RFC 7946 checks.
    collection = json.loads(json.dumps(collection, allow_nan=False))
    describe_collection("Tool artifact validation", collection)
    return collection


def create_data_buffer(data: BufferInput, collection: dict) -> dict:
    from copy import deepcopy
    from shapely.geometry import shape
    from shapely.ops import unary_union
    distance_m = data.distance * (1000 if data.unit == "km" else 1)
    crs = regional_crs(collection, distance_m, batch_dissolve=data.dissolve)
    metadata = {"distance_m": distance_m, "unit": data.unit, "distance": data.distance,
                "source_crs": "EPSG:4326", "output_crs": "EPSG:4326", "dissolve": data.dissolve,
                "source_count": len(collection["features"]), "calculation_crs": crs.to_string() if crs else None}
    output = {"type": "FeatureCollection", "features": [], "metadata": metadata}
    if crs is None:
        return output
    forward = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    backward = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    batches = []
    buffers = []
    for feature in collection["features"]:
        projected = transform(forward.transform, shape(feature["geometry"]))
        if projected.is_empty or not projected.is_valid:
            raise ValueError("source geometry is invalid after metric projection")
        buffers.append(projected.buffer(distance_m, quad_segs=32))
        if data.dissolve and len(buffers) == MAX_BUFFER_FEATURES:
            batches.append(unary_union(buffers))
            buffers.clear()
    if data.dissolve:
        if buffers:
            batches.append(unary_union(buffers))
        metric_geometries = batches if len(batches) == 1 else [unary_union(batches)]
    else:
        metric_geometries = buffers
    for index, metric in enumerate(metric_geometries):
        result = transform(backward.transform, metric)
        if result.is_empty or not result.is_valid:
            raise ValueError("buffer result is invalid after WGS84 reprojection")
        for coords in _coordinates(mapping(result)["coordinates"]):
            if not (-180 < coords[0] < 180 and -90 < coords[1] < 90):
                raise ValueError("buffer result crosses the antimeridian or reaches a pole")
        if result.bounds[2] - result.bounds[0] > 180:
            raise ValueError("buffer result crosses the antimeridian")
        if data.dissolve:
            feature = {"type": "Feature", "geometry": mapping(result), "properties": None,
                       "provenance": {"source_indices": list(range(metadata["source_count"]))}}
        else:
            feature = deepcopy(collection["features"][index])
            feature.pop("bbox", None)
            feature["geometry"] = mapping(result)
            feature["provenance"] = {"source_index": index, "source_id": feature.get("id")}
        output["features"].append(feature)
    return checked_collection(output)


def polygon_mask(collection: dict):
    from shapely.geometry import shape
    from shapely.ops import unary_union
    # Validate all types before the empty-source shortcut: a point mask is
    # incompatible even if it would have produced no intersections.
    for feature in collection["features"]:
        if feature["geometry"]["type"] not in ("Polygon", "MultiPolygon"):
            raise ValueError("right reference must contain only Polygon or MultiPolygon mask features")
    mask = unary_union([shape(feature["geometry"]) for feature in collection["features"]])
    if not mask.is_valid:
        raise ValueError("merged polygon mask is invalid")
    return mask


def _supported_parts(geometry):
    if geometry.is_empty:
        return
    if geometry.geom_type == "GeometryCollection":
        for part in geometry.geoms:
            yield from _supported_parts(part)
    else:
        yield geometry


def intersect_collections(left: dict, right: dict) -> dict:
    from copy import deepcopy
    from shapely.geometry import shape
    from .data import MAX_FEATURES
    mask = polygon_mask(right)
    features = []
    for index, feature in enumerate(left["features"]):
        clipped = shape(feature["geometry"]).intersection(mask)
        parts = list(_supported_parts(clipped))
        for split_index, part in enumerate(parts):
            if len(features) >= MAX_FEATURES:
                raise ValueError(f"intersection result exceeds the {MAX_FEATURES} feature limit")
            output = deepcopy(feature)
            output.pop("bbox", None)
            output["geometry"] = mapping(part)
            output["provenance"] = {"source_index": index, "source_id": feature.get("id"),
                                    "split_index": split_index, "split_count": len(parts)}
            features.append(output)
    return checked_collection({"type": "FeatureCollection", "features": features,
                               "metadata": {"source_count": len(left["features"]),
                                            "mask_count": len(right["features"]), "matched_count": len(features),
                                            "mask_dissolved": True}})
