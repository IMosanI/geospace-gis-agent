"""Two-dimensional planar WGS84 vector operations and compile contracts."""
from copy import deepcopy
from functools import partial

from shapely.geometry import mapping
from shapely.ops import unary_union

from ..data import GEOMETRY_TYPES, MAX_FEATURES, validate_geometry
from ..geometry import _coordinates, checked_collection, polygon_mask
from ..registry import Registration, SourceState, resolve_source
from ..schemas import DataRef, GeoModuleSpec, GeoToolSpec, StrictModel


class UnaryInput(StrictModel):
    source: DataRef


class DifferenceInput(UnaryInput):
    mask: DataRef


POLYGONS = {"Polygon", "MultiPolygon"}


def validate_source(collection, polygons=False):
    collection = checked_collection(collection)
    geometries = []
    for feature in collection["features"]:
        geometry = feature["geometry"]
        if polygons and geometry["type"] not in POLYGONS:
            raise ValueError("reference must contain only Polygon or MultiPolygon features")
        if any(len(position) != 2 for position in _coordinates(geometry["coordinates"])):
            raise ValueError("vector operations require strictly 2D coordinates; altitude is unsupported")
        geometries.append(validate_geometry(geometry))
    return geometries


def global_geometry(operation, geometries):
    merged = unary_union(geometries)
    if operation == "convex_hull":
        result = merged.convex_hull
        if result.geom_type != "Polygon":
            raise ValueError("convex hull requires non-collinear coordinates forming a Polygon")
        return result
    if operation == "envelope":
        west, south, east, north = merged.bounds
        if west >= east or south >= north:
            raise ValueError("envelope requires positive width and height")
        return merged.envelope
    return merged


def calculate(operation, source, mask=None):
    geometries = validate_source(source, operation in {"dissolve", "difference"})
    merged_mask = None
    if mask is not None:
        validate_source(mask, True)
        merged_mask = polygon_mask(mask)
    features = []
    if operation in {"convex_hull", "envelope", "dissolve"}:
        if geometries:
            result = global_geometry(operation, geometries)
            features.append({"type": "Feature", "geometry": mapping(result), "properties": None,
                             "provenance": {"source_indices": list(range(len(geometries)))}})
    else:
        for index, (feature, geometry) in enumerate(zip(source["features"], geometries)):
            if operation == "centroid":
                parts = [geometry.centroid]
            elif operation == "explode":
                parts = list(geometry.geoms) if geometry.geom_type.startswith("Multi") else [geometry]
            else:
                difference = geometry.difference(merged_mask)
                parts = [] if difference.is_empty else [difference]
            for split_index, part in enumerate(parts):
                if len(features) >= MAX_FEATURES:
                    raise ValueError(f"{operation} result exceeds the {MAX_FEATURES} feature limit")
                output = deepcopy(feature)
                output.pop("bbox", None)
                output["geometry"] = mapping(part)
                output["provenance"] = {"source_index": index, "source_id": feature.get("id")}
                if operation == "explode":
                    output["provenance"].update(split_index=split_index, split_count=len(parts))
                features.append(output)
    metadata = {"source_count": len(geometries), "matched_count": len(features),
                "output_crs": "EPSG:4326", "calculation_crs": "EPSG:4326", "operation": operation}
    if mask is not None:
        metadata.update(mask_count=len(mask["features"]), mask_dissolved=True)
    return checked_collection({"type": "FeatureCollection", "features": features, "metadata": metadata})


def execute(operation, data, store):
    _, collection, provenance = resolve_source(store, data.source)
    sources = [provenance]
    mask = None
    if operation == "difference":
        _, mask, provenance = resolve_source(store, data.mask)
        sources.append(provenance)
    return calculate(operation, collection, mask), sources


def preflight(operation, data, sources):
    polygon_only = operation in {"dissolve", "difference"}
    for slot in ("source", "mask") if operation == "difference" else ("source",):
        descriptor, collection = sources[slot]
        if set(descriptor.geometry_types) - (POLYGONS if polygon_only else GEOMETRY_TYPES):
            raise ValueError("reference must produce " + ("Polygon/MultiPolygon" if polygon_only else "supported vector geometries"))
        if collection is not None:
            geometries = validate_source(collection, polygon_only)
            if slot == "source" and geometries and operation in {"convex_hull", "envelope"}:
                global_geometry(operation, geometries)
    source = sources["source"]
    descriptor = source.descriptor
    global_output = operation in {"convex_hull", "envelope", "dissolve"}
    output_types = ["Point"] if operation == "centroid" else ["Polygon"] if operation in {"convex_hull", "envelope"} else ["Polygon", "MultiPolygon"] if polygon_only else ["Point", "LineString", "Polygon"]
    return SourceState(descriptor.model_copy(update={"geometry_types": output_types if descriptor.feature_count else [],
                                                    "fields": [] if global_output else descriptor.fields}),
                       fields_known=global_output or source.fields_known)


def eligible(operation, primary, secondary):
    if primary is None:
        return False
    if operation in {"dissolve", "difference"} and set(primary.geometry_types) - POLYGONS:
        return False
    return operation != "difference" or secondary is not None and set(secondary.geometry_types) <= POLYGONS


def definitions():
    items = [("centroid", "Feature centroids", "Compute each feature centroid, preserving properties and IDs."),
             ("convex_hull", "Global convex hull", "Compute one polygon hull of all source coordinates; non-collinear input required."),
             ("envelope", "Global envelope", "Compute one axis-aligned bounding polygon; positive width and height required."),
             ("explode", "Explode multipart features", "Split multipart geometries into single parts, preserving properties, IDs and polygon holes."),
             ("dissolve", "Dissolve polygons", "Union all Polygon/MultiPolygon features, preserving holes and clearing properties."),
             ("difference", "Polygon difference", "Subtract a dissolved polygon mask from each source polygon, preserving properties and IDs.")]
    from .web_vector import definitions as web_definitions
    return [Registration(GeoToolSpec(id="vector." + operation, name=name,
                        description=description + " Strictly 2D planar EPSG:4326; coordinates are degrees, not metric distances or areas.",
                        input_schema=(DifferenceInput if operation == "difference" else UnaryInput).model_json_schema(),
                        version="1.0.0", output_kind="FeatureCollection", output_media_type="application/geo+json"),
                        DifferenceInput if operation == "difference" else UnaryInput,
                        partial(execute, operation), ("source", "mask") if operation == "difference" else ("source",),
                        partial(preflight, operation), partial(eligible, operation)) for operation, name, description in items] + web_definitions()


def module_definition():
    from ..modules import ModuleDefinition
    from .basic_analysis import definitions as basic_definitions
    from .analysis_extensions import definitions as analysis_definitions
    from .spatial_summary import definitions as summary_definitions
    registrations = tuple(definitions()+basic_definitions()+analysis_definitions()+summary_definitions())
    return ModuleDefinition(GeoModuleSpec(id="vector.operations", name="Vector operations", version="1.0.0",
                            description="Strictly 2D planar WGS84 geometry transformations.",
                            tool_ids=[item.spec.id for item in registrations]), registrations)
