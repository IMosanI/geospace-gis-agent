"""Controlled registration couples version, contracts, output and handler.

Only application code can register handlers. No HTTP or model input can register
Python, scripts or expression evaluators. Both API entry points use dispatch().
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
from uuid import uuid4

from pydantic import BaseModel

from .data import describe_collection, query_collection
from .geometry import checked_collection, create_data_buffer, create_point_buffer, intersect_collections
from .schemas import BufferInput, DataRef, DescribeInput, GeoToolSpec, IntersectionInput, QueryInput, RunRecord


class ToolError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class Registration:
    spec: GeoToolSpec
    model: type[BaseModel]
    handler: Callable
    reference_slots: tuple[str, ...]


_REGISTRY: dict[str, Registration] = {}


def register_tool(spec, model, handler, reference_slots=()):
    if spec.id in _REGISTRY:
        raise ValueError("tool is already registered")
    _REGISTRY[spec.id] = Registration(spec, model, handler, reference_slots)


def get_registration(tool_id: str):
    return _REGISTRY.get(tool_id)


def list_tools() -> list[GeoToolSpec]:
    return [registration.spec for registration in _REGISTRY.values()]


def get_tool(tool_id: str) -> GeoToolSpec | None:
    registration = get_registration(tool_id)
    return registration.spec if registration else None


def resolve_source(store, reference: DataRef):
    if reference.kind == "dataset":
        dataset = store.get_dataset(reference.id)
        if dataset is None:
            raise ToolError("dataset not found", 404)
        descriptor, collection = dataset
        provenance = {**reference.model_dump(), "version": descriptor.version}
        if descriptor.source is not None:
            provenance["origin"] = descriptor.source.model_dump(mode="json")
        return descriptor, collection, provenance
    artifact = store.get_artifact(reference.id)
    if artifact is None:
        raise ToolError("artifact not found", 404)
    body = artifact[0]
    if body.get("type") == "Feature":
        collection = {"type": "FeatureCollection", "features": [body]}
    elif body.get("type") == "FeatureCollection":
        collection = body
    else:
        raise ToolError("artifact must be a geometry Feature or FeatureCollection; DatasetSummary is not geometry")
    descriptor = describe_collection("Artifact " + reference.id, collection)
    # This descriptor is transient validation metadata, never a new dataset ID.
    return descriptor, collection, {**reference.model_dump(), "version": descriptor.version}


def source_ref(data):
    return data.source or DataRef(kind="dataset", id=data.dataset_id)


def _buffer(data, store):
    if data.source is None:
        return create_point_buffer(data), []
    _, collection, provenance = resolve_source(store, data.source)
    return create_data_buffer(data, collection), [provenance]


def _query(data, store):
    reference = source_ref(data)
    descriptor, collection, provenance = resolve_source(store, reference)
    result = query_collection(descriptor, collection, data)
    if reference.kind == "artifact":
        result["metadata"].pop("dataset_id", None)
    result["metadata"]["source"] = reference.model_dump()
    return checked_collection(result), [provenance]


def _describe(data, store):
    reference = source_ref(data)
    descriptor, _, provenance = resolve_source(store, reference)
    if reference.kind == "dataset":
        result = {"type": "DatasetSummary", "dataset": descriptor.model_dump(mode="json")}
    else:
        result = {"type": "DatasetSummary", "source": reference.model_dump(),
                  "summary": descriptor.model_dump(mode="json", exclude={"id", "created_at"})}
    return result, [provenance]


def _intersection(data, store):
    _, left, left_provenance = resolve_source(store, data.left)
    _, right, right_provenance = resolve_source(store, data.right)
    return intersect_collections(left, right), [left_provenance, right_provenance]


def dispatch(tool_id, raw_input, store, context, prompt=None, *, persist_failure=False):
    """One validated handler path shared by runs and workflows."""
    from shapely.errors import GEOSException
    from pyproj.exceptions import ProjError
    registration = get_registration(tool_id)
    if registration is None:
        raise ToolError("unknown tool_id", 404)
    data = registration.model.model_validate(raw_input)
    record = RunRecord(id=str(uuid4()), status="succeeded", tool_id=tool_id,
                       tool_version=registration.spec.version, prompt=prompt,
                       created_at=datetime.now(timezone.utc), context=context, input=raw_input)
    try:
        # Capture resolved sources even if a later calculation fails.
        refs = [getattr(data, slot, None) for slot in registration.reference_slots]
        if getattr(data, "dataset_id", None) is not None:
            refs.append(DataRef(kind="dataset", id=data.dataset_id))
        for reference in refs:
            if reference is not None:
                record.sources.append(resolve_source(store, reference)[2])
        artifact, sources = registration.handler(data, store)
        record.sources = sources
        if not isinstance(artifact, dict) or artifact.get("type") not in registration.spec.output_kind.split("|"):
            raise ValueError("handler output type does not match the registered contract")
        artifact_id = str(uuid4())
        record.artifact_id = artifact_id
        if tool_id == "vector.buffer" and artifact["type"] == "Feature":
            artifact["id"] = artifact_id
        metadata = artifact.setdefault("metadata", {})
        metadata.update(tool_id=tool_id, tool_version=registration.spec.version, sources=sources)
        import json
        from .data import MAX_DATASET_BYTES
        from .json_values import validate_web_json_numbers
        validate_web_json_numbers(artifact)
        encoded = json.dumps(artifact, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(encoded) > MAX_DATASET_BYTES:
            raise ValueError("artifact exceeds the " + str(MAX_DATASET_BYTES) + " byte limit")
        # Validate full output after provenance metadata is attached, including
        # legacy point buffers that may become unrepresentable at tiny radii.
        if artifact["type"] == "FeatureCollection":
            artifact = checked_collection(artifact)
        elif artifact["type"] == "Feature":
            artifact = checked_collection({"type": "FeatureCollection", "features": [artifact]})["features"][0]
    except Exception as error:
        controlled = isinstance(error, (ValueError, GEOSException, ProjError))
        message = str(error) if controlled else "tool execution failed (" + type(error).__name__ + ")"
        if not persist_failure:
            raise ToolError(message, getattr(error, "status_code", 422) if controlled else 500) from error
        record.status, record.artifact_id, record.error = "failed", None, message
        artifact = None
    # Storage failures are not disguised as geometry failures or retried with
    # a second write. A run and its artifact commit in one transaction.
    store.save_run(record, artifact, registration.spec.output_media_type)
    return record


for tool_id, name, description, model, output, handler, slots in [
    ("vector.buffer", "Metric buffer", "Create a metric buffer around a WGS84 point or regional source vector data; m or km, maximum 100 km.", BufferInput, "Feature|FeatureCollection", _buffer, ("source",)),
    ("data.describe", "Source summary", "Describe selected dataset or geometry artifact fields, counts, WGS84 extent and version.", DescribeInput, "DatasetSummary", _describe, ("source",)),
    ("vector.query", "Vector query", "Filter a selected dataset or geometry artifact by attributes and/or WGS84 bbox intersection.", QueryInput, "FeatureCollection", _query, ("source",)),
    ("vector.intersection", "Polygon mask intersection", "Clip left vector data against a selected right Polygon/MultiPolygon mask, merging overlapping masks before clipping. Requires both input datasets and an eligible polygon mask.", IntersectionInput, "FeatureCollection", _intersection, ("left", "right")),
]:
    register_tool(GeoToolSpec(id=tool_id, name=name, description=description,
                             input_schema=model.model_json_schema(), version="2.0.0",
                             output_kind=output,
                             output_media_type="application/json" if output == "DatasetSummary" else "application/geo+json"),
                  model, handler, slots)

# Compatibility for callers that inspect the input contract by ID.
INPUT_MODELS = {key: registration.model for key, registration in _REGISTRY.items()}
