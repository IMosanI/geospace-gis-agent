"""Shared API contracts for tools, map context, runs and buffer inputs."""

from datetime import datetime
from math import cos, radians
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .json_values import finite_web_number, validate_web_json_numbers


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class GeoPoint(StrictModel):
    type: Literal["Point"]
    coordinates: tuple[float, float]

    @field_validator("coordinates", mode="before")
    @classmethod
    def strict_position(cls, value):
        if not isinstance(value, (list, tuple)) or any(not finite_web_number(x) for x in value):
            raise ValueError("coordinates must be finite numbers; boolean/string coercion is not allowed")
        return value


class GeoContext(StrictModel):
    """Client map state. Coordinates and extent are always WGS84 longitude/latitude."""

    client: Literal["web", "qgis", "mobile"] = "web"
    crs: Literal["EPSG:4326"] = "EPSG:4326"
    extent: tuple[float, float, float, float] | None = None
    selected_layer_id: str | None = None

    @model_validator(mode="after")
    def valid_extent(self):
        if self.extent is not None:
            west, south, east, north = self.extent
            if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
                raise ValueError("extent must be [west, south, east, north] in EPSG:4326")
        return self


class DataRef(StrictModel):
    version: str | None = Field(default=None, min_length=1, max_length=128, exclude_if=lambda value: value is None)
    kind: Literal["dataset", "artifact"]
    id: str = Field(min_length=1, max_length=128)


class NodeRef(StrictModel):
    node_id: str = Field(min_length=1, max_length=64)


class BufferInput(StrictModel):
    geometry: GeoPoint | None = None
    coordinate: tuple[float, float] | None = None
    source: DataRef | None = None
    dissolve: bool = True
    distance: float = Field(gt=0, description="Buffer distance in the specified unit")
    unit: Literal["m", "km"] = "m"

    @field_validator("distance", mode="before")
    @classmethod
    def strict_distance(cls, value):
        if not finite_web_number(value):
            raise ValueError("distance must be a finite number; boolean/string coercion is not allowed")
        return value

    @field_validator("coordinate", mode="before")
    @classmethod
    def strict_coordinate(cls, value):
        if value is not None:
            return GeoPoint.strict_position(value)
        return value

    @field_validator("dissolve", mode="before")
    @classmethod
    def strict_dissolve(cls, value):
        if not isinstance(value, bool):
            raise ValueError("dissolve must be boolean")
        return value

    @model_validator(mode="after")
    def valid_point(self):
        if sum(value is not None for value in (self.geometry, self.coordinate, self.source)) != 1:
            raise ValueError("provide exactly one of geometry, coordinate or source")
        if self.source is None and "dissolve" in self.model_fields_set:
            raise ValueError("dissolve is only supported with source data")
        distance_m = self.distance * (1000 if self.unit == "km" else 1)
        if distance_m > 100_000:
            raise ValueError("buffer distance must be at most 100 km")

        if self.source is not None:
            return self
        lon, lat = self.geometry.coordinates if self.geometry else self.coordinate
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("point must be [longitude, latitude] in EPSG:4326")

        # This endpoint emits one ordinary GeoJSON Polygon. Crossing the
        # antimeridian or enclosing a pole would need split/wrapped geometry.
        # 110 km/degree is deliberately below WGS84 meridional and zonal
        # metres/degree, making both angular bounds conservative.
        furthest_lat = abs(lat) + distance_m / 110_000
        if furthest_lat >= 90:
            raise ValueError("buffer may reach a pole; polar buffers are not supported")
        max_lon_span = distance_m / (110_000 * cos(radians(furthest_lat)))
        if abs(lon) + max_lon_span >= 180:
            raise ValueError("buffer may cross the antimeridian; split buffers are not supported")
        return self


class GeoModuleSpec(StrictModel):
    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=64)
    description: str
    dependencies: list[str] = Field(default_factory=list)
    enabled: bool = False
    source: Literal["builtin", "external"] = "builtin"
    tool_ids: list[str]


class ToolLocalization(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(max_length=2000)
    aliases: list[Annotated[str, Field(min_length=2, max_length=120)]] = Field(default_factory=list, max_length=32)


class GeoToolSpec(StrictModel):
    id: str
    name: str
    description: str
    input_schema: dict
    output_media_type: str = "application/geo+json"
    version: str
    output_kind: str
    module_id: str | None = None
    localizations: dict[str, ToolLocalization] = Field(default_factory=dict, max_length=16)


class RunRequest(StrictModel):
    tool_id: str = "vector.buffer"
    prompt: str | None = None
    input: dict[str, Any]
    context: GeoContext = Field(default_factory=GeoContext)


class RunRecord(StrictModel):
    id: str
    status: Literal["succeeded", "failed"]
    tool_id: str
    artifact_id: str | None = None
    error: str | None = None
    prompt: str | None = None
    created_at: datetime
    context: GeoContext
    input: dict[str, Any] | None = None
    tool_version: str | None = None
    implementation_id: str | None = None
    sources: list[dict[str, Any]] = Field(default_factory=list)


class ToolRouteRequest(StrictModel):
    raster_id: str | None = Field(default=None,min_length=1,max_length=128)
    goal: str = Field(min_length=3, max_length=1000)
    dataset_id: str | None = Field(default=None, min_length=1, max_length=128)
    secondary_dataset_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def nonblank_goal(self):
        if not self.goal.strip():
            raise ValueError("goal cannot be blank")
        return self


class ToolDecision(StrictModel):
    choice: str
    confidence: float = Field(ge=0, le=1)
    probabilities: dict[str, float]
    model: str
    usage: dict[str, int]
    decision_scope: Literal["registered_tool_selection"]


class DatasetField(StrictModel):
    name: str
    type: Literal["string", "number", "boolean", "null", "mixed"]


class DatasetDescriptor(StrictModel):
    id: str
    name: str
    version: str
    feature_count: int
    geometry_types: list[str]
    fields: list[DatasetField]
    bbox: tuple[float, float, float, float] | None
    byte_size: int
    created_at: datetime
    source: "SourceProvenance | None" = None
    provenance: dict = Field(default_factory=dict)


class DatasetUpload(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    geojson: dict[str, Any]

    @model_validator(mode="after")
    def nonblank_name(self):
        if not self.name.strip():
            raise ValueError("name cannot be blank")
        return self


class DescribeInput(StrictModel):
    dataset_id: str | None = Field(default=None, min_length=1, max_length=128)
    source: DataRef | None = None

    @model_validator(mode="after")
    def single_source(self):
        if (self.dataset_id is None) == (self.source is None):
            raise ValueError("provide exactly one of dataset_id or source")
        return self


class IntersectionInput(StrictModel):
    left: DataRef
    right: DataRef


class QueryInput(DescribeInput):
    bbox: tuple[float, float, float, float] | None = None
    field: str | None = None
    operator: Literal["eq", "contains", "gt", "gte", "lt", "lte"] | None = None
    value: Any = None

    @field_validator("bbox", mode="before")
    @classmethod
    def numeric_bbox(cls, value):
        if value is not None and (not isinstance(value, (list, tuple)) or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in value)):
            raise ValueError("bbox coordinates must be numbers")
        validate_web_json_numbers(value)
        return value

    @field_validator("value", mode="before")
    @classmethod
    def safe_query_numbers(cls, value):
        validate_web_json_numbers(value)
        return value

    @model_validator(mode="after")
    def valid_filters(self):
        if self.bbox is not None:
            west, south, east, north = self.bbox
            if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
                raise ValueError("bbox must be [west, south, east, north] in WGS84 with positive area")
        supplied = self.model_fields_set
        if self.field is not None:
            if self.operator is None or "value" not in supplied:
                raise ValueError("field, operator and value must be provided together")
        elif "operator" in supplied or "value" in supplied:
            raise ValueError("operator and value require a field")
        if self.operator in ("gt", "gte", "lt", "lte"):
            if not finite_web_number(self.value):
                raise ValueError("numeric comparisons require a finite number value; boolean is not a number")
        if self.operator == "contains" and not isinstance(self.value, str):
            raise ValueError("contains requires a string value")
        import json
        try:
            json.dumps(self.value, allow_nan=False)
        except (ValueError, TypeError):
            raise ValueError("value must be finite JSON")
        return self


class WorkflowNode(StrictModel):
    id: str = Field(min_length=1, max_length=64)
    tool_id: str = Field(min_length=1, max_length=128)
    input: dict[str, Any]
    depends_on: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("id")
    @classmethod
    def nonblank_id(cls, value):
        if not value.strip():
            raise ValueError("node id cannot be blank")
        return value


class WorkflowRequest(StrictModel):
    schema_version: Literal["1.0.0"]
    name: str = Field(min_length=1, max_length=200)
    nodes: list[WorkflowNode] = Field(min_length=1, max_length=12)
    context: GeoContext = Field(default_factory=GeoContext)
    output_node_id: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value):
        if not value.strip():
            raise ValueError("workflow name cannot be blank")
        return value


class StepRecord(StrictModel):
    id: str
    tool_id: str
    status: Literal["pending", "running", "succeeded", "failed", "skipped"] = "pending"
    run_id: str | None = None
    artifact_id: str | None = None
    error: str | None = None


class WorkflowRecord(StrictModel):
    id: str
    name: str
    status: Literal["running", "succeeded", "failed"]
    created_at: datetime
    context: GeoContext
    graph: dict[str, Any]
    nodes: list[StepRecord]
    execution_order: list[str] = Field(default_factory=list)
    final_artifact_id: str | None = None
    error: str | None = None


# The server-owned registry authorizes kinds; bounded identifiers allow injected adapters.
SourceKind = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")]


class SourceCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    kind: SourceKind
    endpoint: str = Field(min_length=1, max_length=2048)

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value):
        if not value.strip():
            raise ValueError("name cannot be blank")
        return value.strip()


class SourceCollection(StrictModel):
    id: str = Field(min_length=1, max_length=128)
    title: str = Field(max_length=500)
    description: str | None = Field(default=None, max_length=2000)
    bbox: tuple[float, float, float, float] | None = None
    geometry_type: str | None = Field(default=None, max_length=100)


class SourceRecord(StrictModel):
    id: str
    name: str
    kind: SourceKind
    adapter_version: str | None = Field(default=None, min_length=1, max_length=2000)
    endpoint: str
    created_at: datetime
    collections: list[SourceCollection]
    collections_truncated: bool


class SourceImport(StrictModel):
    collection_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    bbox: tuple[float, float, float, float] | None = None
    max_features: int = Field(default=1000, ge=1, le=10000, strict=True)

    @field_validator("name", "collection_id")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("value cannot be blank")
        return value.strip()

    @field_validator("bbox", mode="before")
    @classmethod
    def numeric_bbox(cls, value):
        return QueryInput.numeric_bbox(value)

    @model_validator(mode="after")
    def valid_bbox(self):
        if self.bbox is not None:
            w, s, e, n = self.bbox
            if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
                raise ValueError("bbox must be WGS84 longitude/latitude with positive area")
        return self


class SourceProvenance(StrictModel):
    source_id: str
    kind: SourceKind
    adapter_version: str | None = Field(default=None, min_length=1, max_length=2000)
    endpoint: str
    collection_id: str
    query_bbox: tuple[float, float, float, float] | None = None
    fetched_at: datetime
    feature_count: int = Field(ge=0, strict=True)
    page_count: int = Field(ge=0, strict=True)
    complete: Literal[True]


DatasetDescriptor.model_rebuild()
