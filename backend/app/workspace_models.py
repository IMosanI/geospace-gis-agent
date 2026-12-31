"""Host-independent GIS project, layer and asynchronous task contracts."""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator

from .schemas import GeoContext, GeoPoint, StrictModel
from .json_values import validate_web_json_numbers

Identifier = Annotated[str, Field(min_length=1, max_length=128)]
Name = Annotated[str, Field(min_length=1, max_length=200)]


class ProjectCreate(StrictModel):
    name: Name

    @field_validator("name")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("name cannot be blank")
        return value.strip()


DEFAULT_CAMERA = ((104.07, 30.67), 9.0)


class MapView(StrictModel):
    center: tuple[float, float] = DEFAULT_CAMERA[0]
    zoom: float = Field(default=DEFAULT_CAMERA[1], ge=0, le=24, strict=True)
    basemap: Literal["blank", "osm", "satellite"] = "blank"
    crs: str = "EPSG:3857"
    mode: Literal["2d", "3d"] = "2d"
    terrain_source: Identifier = "auto"
    vertical_exaggeration: float = Field(default=1.0, ge=0.0, le=20.0, allow_inf_nan=False, strict=True)
    elevation_base: float = Field(default=0.0, ge=-12000.0, le=12000.0, allow_inf_nan=False, strict=True)
    elevation_clamp_base: bool = Field(default=False, strict=True)
    bearing: float = Field(default=0, ge=-180, le=180, allow_inf_nan=False, strict=True)
    pitch: float = Field(default=0, ge=0, le=85, allow_inf_nan=False, strict=True)

    @field_validator("vertical_exaggeration", "elevation_base", mode="before")
    @classmethod
    def reject_bool_elevation_numbers(cls, value):
        if isinstance(value, bool):
            raise ValueError("elevation value must be a finite number, not bool")
        return value

    @field_validator("crs")
    @classmethod
    def projection(cls, value):
        from .projection_api import projection_info
        return projection_info(value)["code"]

    @field_validator("center", mode="before")
    @classmethod
    def position(cls, value):
        GeoPoint.strict_position(value)
        if len(value) != 2 or not -180 <= value[0] <= 180 or not -90 <= value[1] <= 90:
            raise ValueError("center must be WGS84 longitude/latitude")
        return value


class ResourceRef(StrictModel):
    kind: Literal["dataset", "raster", "artifact", "wms", "gee-scene"]
    id: Identifier
    version: Identifier


class RasterDisplay(StrictModel):
    mode: Literal["single", "rgb"] = "single"
    band: int = Field(default=1, ge=1, le=16, strict=True)
    red: int = Field(default=1, ge=1, le=16, strict=True)
    green: int = Field(default=2, ge=1, le=16, strict=True)
    blue: int = Field(default=3, ge=1, le=16, strict=True)
    palette: Literal["gray", "viridis", "terrain", "blue-red", "heat"] = "gray"
    stretch: Literal["minmax", "percentile", "manual"] = "minmax"
    minimum: float | None = Field(default=None, allow_inf_nan=False, strict=True)
    maximum: float | None = Field(default=None, allow_inf_nan=False, strict=True)
    gamma: float = Field(default=1, ge=0.1, le=5, allow_inf_nan=False, strict=True)

    @model_validator(mode="after")
    def manual_range(self):
        if self.stretch == "manual" and (self.minimum is None or self.maximum is None or self.minimum >= self.maximum):
            raise ValueError("manual stretch requires finite minimum < maximum in calibrated source band units")
        return self


class VectorClassification(StrictModel):
    field: str = Field(min_length=1, max_length=200)
    method: Literal['equal_interval', 'quantile'] = 'equal_interval'
    classes: int = Field(default=5, ge=2, le=9, strict=True)
    palette: Literal['blues', 'warm', 'viridis'] = 'blues'
    missing_color: str = Field(default='#8b929c', pattern=r'^#[0-9a-fA-F]{6}$')


class WmsDisplay(StrictModel):
    style: str = Field(default='', max_length=500)


class VectorExtrusion(StrictModel):
    enabled: bool = Field(default=False, strict=True)
    mode: Literal["upward", "to_top", "curtain"] = "upward"
    height_mode: Literal["constant", "field"] = "constant"
    height: float = Field(default=50.0, ge=0.0, le=100000.0, allow_inf_nan=False, strict=True)
    height_field: str | None = Field(default=None, min_length=1, max_length=200)
    height_scale: float = Field(default=1.0, ge=0.0, le=10000.0, allow_inf_nan=False, strict=True)
    base_mode: Literal["constant", "field"] = "constant"
    base: float = Field(default=0.0, ge=-12000.0, le=100000.0, allow_inf_nan=False, strict=True)
    base_field: str | None = Field(default=None, min_length=1, max_length=200)
    base_scale: float = Field(default=1.0, ge=0.0, le=10000.0, allow_inf_nan=False, strict=True)
    use_scene_base: bool = Field(default=False, strict=True)
    vertical_gradient: bool = Field(default=True, strict=True)

    @field_validator("height", "height_scale", "base", "base_scale", mode="before")
    @classmethod
    def reject_bool_extrusion_numbers(cls, value):
        if isinstance(value, bool):
            raise ValueError("extrusion value must be a finite number, not bool")
        return value

    @model_validator(mode="after")
    def field_requirements(self):
        if self.enabled and self.height_mode == "field" and not self.height_field:
            raise ValueError("field height mode requires height_field")
        if self.enabled and self.base_mode == "field" and not self.base_field:
            raise ValueError("field base mode requires base_field")
        return self


class LayerStyle(StrictModel):
    line_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    point_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    point_radius: float = Field(default=5, ge=1, le=30, strict=True)
    wms: WmsDisplay | None = None
    classification: VectorClassification | None = None
    extrusion: VectorExtrusion | None = None
    raster: RasterDisplay | None = None
    color: str = Field(default="#c98a45", pattern=r"^#[0-9a-fA-F]{6}$")
    opacity: float = Field(default=1, ge=0, le=1, strict=True)
    outline: str = Field(default="#e2c8a8", pattern=r"^#[0-9a-fA-F]{6}$")
    width: float = Field(default=1, ge=0, le=20, strict=True)

    @model_validator(mode='after')
    def display_type(self):
        if sum(value is not None for value in (self.wms, self.raster, self.classification)) > 1:
            raise ValueError('WMS, raster and graduated vector display settings cannot be combined')
        if self.extrusion is not None and (self.wms is not None or self.raster is not None):
            raise ValueError('3D extrusion settings require a vector layer')
        return self


class LayerCreate(StrictModel):
    name: Name
    resource: ResourceRef
    visible: bool = Field(default=True, strict=True)
    style: LayerStyle = Field(default_factory=LayerStyle)

    @field_validator("name")
    @classmethod
    def nonblank(cls, value):
        return ProjectCreate.nonblank(value)


class LegacySource(StrictModel):
    path: str = Field(max_length=4096)
    kind: Literal["vector", "raster", "wms"]
    origin: Literal["ccb", "qgis", "arcgis"] | None = None
    layer: str | None = Field(default=None, max_length=200)


class LayerRecord(LayerCreate):
    legacy_source: LegacySource | None = None
    source_revision: int = Field(default=0, ge=0)
    id: str
    project_id: str
    created_at: datetime


class PaneLayer(StrictModel):
    layer_id: Identifier
    visible: bool
    style_override: LayerStyle | None = None


class MapFrame(StrictModel):
    id: str = Field(pattern=r'^p[1-4]$')
    name: Name
    view: MapView
    fit_mode: Literal['auto','manual'] = 'auto'
    layers: list[PaneLayer] = Field(max_length=100)
    linked: bool = True


class LayerGroup(StrictModel):
    name: Name
    collapsed: bool = False
    members: list[Identifier] = Field(max_length=100)


class MapWorkspace(StrictModel):
    layout: Literal['single','columns','rows','main','grid']
    active_pane_id: Identifier
    split: tuple[float,float] = (0.5,0.5)
    link: Literal['none','center','scale','camera'] = 'none'
    panes: list[MapFrame] = Field(min_length=1,max_length=4)
    groups: list[LayerGroup] = Field(default_factory=list,max_length=100)

    @model_validator(mode='after')
    def consistent(self):
        count = {'single':1,'columns':2,'rows':2,'main':3,'grid':4}[self.layout]
        ids = [pane.id for pane in self.panes]
        if len(set(ids))!=len(ids) or len(ids)<count or self.active_pane_id not in ids[:count]:
            raise ValueError('图面布局和活动图面不一致')
        if not all(0.15 <= v <= 0.85 for v in self.split):
            raise ValueError('分隔比例超出范围')
        for pane in self.panes:
            if len({entry.layer_id for entry in pane.layers})!=len(pane.layers):
                raise ValueError('图面不能重复引用同一图层')
        members = [key for group in self.groups for key in group.members]
        if len(set(members))!=len(members):
            raise ValueError('图层只能属于一个分组')
        return self

    def remap(self, keys):
        result = self.model_copy(deep=True)
        for pane in result.panes:
            for entry in pane.layers:
                entry.layer_id = keys[entry.layer_id]
            terrain = pane.view.terrain_source
            if terrain not in ('auto','none'):
                pane.view.terrain_source = keys.get(terrain,'auto')
        for group in result.groups:
            group.members = [keys[key] for key in group.members]
        return result


class ProjectUpdate(StrictModel):
    workspace: MapWorkspace | None = None
    revision: int = Field(ge=1, strict=True)
    name: Name | None = None
    view: MapView | None = None
    # An exact permutation prevents accidentally dropping another tab's layers.
    layer_order: list[Identifier] | None = None
    layer_visibility: dict[Identifier, Annotated[bool, Field(strict=True)]] | None = None

    @field_validator("name")
    @classmethod
    def nonblank(cls, value):
        return ProjectCreate.nonblank(value) if value is not None else value


class LayerUpdate(StrictModel):
    revision: int = Field(ge=1, strict=True)
    name: Name | None = None
    visible: bool | None = Field(default=None, strict=True)
    style: LayerStyle | None = None

    @field_validator("name")
    @classmethod
    def nonblank(cls, value):
        return ProjectCreate.nonblank(value) if value is not None else value


class ProjectRecord(StrictModel):
    channels: dict[str,int] = Field(default_factory=dict)
    workspace: MapWorkspace | None = None
    id: str
    name: str
    revision: int = 1
    created_at: datetime
    updated_at: datetime
    view: MapView = Field(default_factory=MapView)
    layers: list[LayerRecord] = Field(default_factory=list)


class TaskCreate(StrictModel):
    preflight_token: str | None = Field(default=None, pattern='^[0-9a-f]{64}$', exclude_if=lambda v: v is None)
    @field_validator("input")
    @classmethod
    def finite_input(cls, value):
        validate_web_json_numbers(value)
        return value

    request_key: Identifier
    tool_id: Identifier
    implementation_id: Identifier | None = None
    input: dict[str, Any]
    context: GeoContext = Field(default_factory=GeoContext)
    prompt: str | None = Field(default=None, max_length=2000)
    output_name: Name | None = None
    publish_layer: bool = Field(default=True, strict=True)
    use_cache: bool = Field(default=False, strict=True)

    @field_validator("output_name")
    @classmethod
    def nonblank(cls, value):
        return ProjectCreate.nonblank(value) if value is not None else value


TaskStatus = Literal["queued", "running", "cancelling", "cancelled", "succeeded", "failed"]


def task_source_snapshot(project, request):
    """Remember a layer-backed primary input without copying any feature data."""
    source = request.input.get('source')
    if isinstance(source, dict):
        for layer in project.layers:
            if (layer.resource.kind, layer.resource.id) == (source.get('kind'), source.get('id')):
                return layer.resource
    return None


class TaskRecord(StrictModel):
    frozen_implementation: str | None = None
    input_versions: list[ResourceRef] = Field(default_factory=list)
    output_resource: ResourceRef | None = None
    output_kind: str | None = None
    publication_error: str | None = None
    empty_result: bool = False
    source_snapshot: ResourceRef | None = None
    tool_version: str | None = None
    execution: dict[str, Any] | None = None
    model_run_id: str | None = None
    publish_layer: bool = True
    id: str
    project_id: str
    request: TaskCreate
    status: TaskStatus
    created_at: datetime
    updated_at: datetime
    attempt: int = 0
    run_id: str | None = None
    artifact_id: str | None = None
    output_layer_id: str | None = None
    error: str | None = None


class TaskEvent(StrictModel):
    sequence: int
    task_id: str
    status: TaskStatus
    at: datetime
    detail: str | None = None


class DrawingCreate(StrictModel):
    request_key: Identifier
    name: Name
    geojson: dict[str, Any]
    style: LayerStyle = Field(default_factory=LayerStyle)

    @field_validator('name')
    @classmethod
    def nonblank(cls,value):
        return ProjectCreate.nonblank(value)

    @field_validator('geojson')
    @classmethod
    def finite(cls,value):
        validate_web_json_numbers(value)
        return value
