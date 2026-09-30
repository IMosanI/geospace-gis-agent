"""Shared API contracts for tools, map context, runs and buffer inputs."""

from datetime import datetime
from math import cos, radians
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .json_values import finite_web_number, validate_web_json_numbers


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class GeoPoint(StrictModel):
    type: Literal["Point"]
    coordinates: tuple[float, float]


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


class BufferInput(StrictModel):
    geometry: GeoPoint | None = None
    coordinate: tuple[float, float] | None = None
    distance: float = Field(gt=0, description="Buffer distance in the specified unit")
    unit: Literal["m", "km"] = "m"

    @model_validator(mode="after")
    def valid_point(self):
        if (self.geometry is None) == (self.coordinate is None):
            raise ValueError("provide exactly one of geometry or coordinate")
        lon, lat = self.geometry.coordinates if self.geometry else self.coordinate
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("point must be [longitude, latitude] in EPSG:4326")
        distance_m = self.distance * (1000 if self.unit == "km" else 1)
        if distance_m > 100_000:
            raise ValueError("buffer distance must be at most 100 km")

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


class GeoToolSpec(StrictModel):
    id: str
    name: str
    description: str
    input_schema: dict
    output_media_type: str = "application/geo+json"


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


class ToolRouteRequest(StrictModel):
    goal: str = Field(min_length=3, max_length=1000)
    dataset_id: str | None = Field(default=None, min_length=1, max_length=128)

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


class DatasetUpload(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    geojson: dict[str, Any]

    @model_validator(mode="after")
    def nonblank_name(self):
        if not self.name.strip():
            raise ValueError("name cannot be blank")
        return self


class DescribeInput(StrictModel):
    dataset_id: str = Field(min_length=1, max_length=128)


class QueryInput(DescribeInput):
    bbox: tuple[float, float, float, float] | None = None
    field: str | None = None
    operator: Literal["eq", "contains", "gte", "lte"] | None = None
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
        if self.operator in ("gte", "lte"):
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
