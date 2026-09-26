"""Shared API contracts for tools, map context, runs and buffer inputs."""

from datetime import datetime
from math import cos, radians
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    input: BufferInput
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


class ToolRouteRequest(StrictModel):
    goal: str = Field(min_length=3, max_length=1000)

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
