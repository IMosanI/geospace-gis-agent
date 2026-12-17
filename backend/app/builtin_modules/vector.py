"""Trusted built-in definitions own execution, preflight, and decision eligibility."""
from ..data import describe_collection, query_collection
from ..geometry import checked_collection, create_data_buffer, create_point_buffer, intersect_collections, polygon_mask, regional_crs
from ..registry import Registration, resolve_source
from ..schemas import BufferInput, DataRef, GeoToolSpec, IntersectionInput, QueryInput, DatasetField

def source_ref(data):
    return data.source or DataRef(kind="dataset", id=data.dataset_id)


def _buffer(data, store):
    if data.source is None:
        return create_point_buffer(data), []
    _, collection, provenance = resolve_source(store, data.source)
    return create_data_buffer(data, collection), [provenance]


def _query(data, store):
    # Retain the historical registry.query_collection test/integration hook.
    from ..registry import query_collection
    reference = source_ref(data)
    descriptor, collection, provenance = resolve_source(store, reference)
    result = query_collection(descriptor, collection, data)
    if reference.kind == "artifact":
        result["metadata"].pop("dataset_id", None)
    result["metadata"]["source"] = reference.model_dump()
    return checked_collection(result), [provenance]


def _intersection(data, store):
    _, left, left_provenance = resolve_source(store, data.left)
    _, right, right_provenance = resolve_source(store, data.right)
    return intersect_collections(left, right), [left_provenance, right_provenance]


def preflight_buffer(data, sources):
    if "source" not in sources:
        # A single-point buffer always produces one polygon with the
        # documented metric properties, inferred without calculating.
        fields = [DatasetField(name=name, type=kind) for name, kind in [("tool_id", "string"), ("center", "mixed"), ("distance_m", "number"), ("source_crs", "string"), ("output_crs", "string"), ("calculation_crs", "string"), ("area_m2", "number")]]
        return (describe_collection("Point buffer contract", {"type": "FeatureCollection", "features": []}).model_copy(update={"feature_count": 1, "geometry_types": ["Polygon"], "fields": fields}), None)
    else:
        descriptor, collection = sources["source"]
        if collection is not None:
            regional_crs(collection, data.distance * (1000 if data.unit == "km" else 1), batch_dissolve=data.dissolve)
        from ..registry import SourceState
        return SourceState(descriptor.model_copy(update={"geometry_types": ["Polygon", "MultiPolygon"] if descriptor.feature_count else [], "fields": [] if data.dissolve else descriptor.fields}), fields_known=data.dissolve or sources["source"].fields_known)

def preflight_intersection(data, sources):
    mask_descriptor, mask = sources["right"]
    if set(mask_descriptor.geometry_types) - {"Polygon", "MultiPolygon"}:
        raise ValueError("right reference must produce Polygon/MultiPolygon masks")
    if mask is not None:
        polygon_mask(mask)
    descriptor, _ = sources["left"]
    from ..registry import SourceState
    return SourceState(descriptor.model_copy(update={"geometry_types": ["Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"]}), fields_known=sources["left"].fields_known)

def preflight_query(data, sources):
    descriptor, collection = sources["source"]
    if collection is not None:
        result = query_collection(descriptor, collection, data)
        return describe_collection("Query preflight", result), result
    if data.field is not None and not sources["source"].fields_known:
        raise ValueError("upstream field contract is unknown; declare a module preflight contract")
    fields = {field.name: field.type for field in descriptor.fields}
    if data.field is not None:
        if data.field not in fields:
            raise ValueError("unknown field: " + data.field)
        required = "number" if data.operator in ("gte", "lte") else "string" if data.operator == "contains" else None
        if required and fields[data.field] not in (required, "mixed"):
            raise ValueError(data.operator + " requires a field containing " + required + " values")
    return sources["source"]


def _primary(primary, secondary):
    return primary is not None

def _mask(primary, secondary):
    return primary is not None and secondary is not None and set(secondary.geometry_types) <= {"Polygon", "MultiPolygon"}

def definitions():
    items = [
        ("vector.buffer", "Metric buffer", "Create a metric buffer around a WGS84 point or regional source vector data; m or km, maximum 100 km.", BufferInput, "Feature|FeatureCollection", _buffer, ("source",), preflight_buffer, lambda primary, secondary: True, True),
        ("vector.query", "Vector query", "Filter a selected dataset or geometry artifact by attributes and/or WGS84 bbox intersection.", QueryInput, "FeatureCollection", _query, ("source",), preflight_query, _primary, False),
        ("vector.intersection", "Polygon mask intersection", "Clip left vector data against a selected right Polygon/MultiPolygon mask, merging overlapping masks before clipping. Requires both input datasets and an eligible polygon mask.", IntersectionInput, "FeatureCollection", _intersection, ("left", "right"), preflight_intersection, _mask, False),
    ]
    return [Registration(GeoToolSpec(id=id, name=name, description=description, input_schema=model.model_json_schema(), version="2.1.0" if id=="vector.query" else "2.0.0", output_kind=output, output_media_type="application/json" if output == "DatasetSummary" else "application/geo+json"), model, handler, slots, preflight, eligible, feature_id) for id,name,description,model,output,handler,slots,preflight,eligible,feature_id in items]


def module_definition():
    from ..modules import ModuleDefinition
    from ..schemas import GeoModuleSpec
    registrations = tuple(definitions())
    return ModuleDefinition(
        GeoModuleSpec(id="vector.analysis", name="Vector analysis", version="1.0.0", description="Metric buffers, vector queries and polygon mask intersections.",
                      tool_ids=[item.spec.id for item in registrations]),
        registrations,
    )
