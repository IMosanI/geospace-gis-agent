"""Portable, bounded processing graph and durable execution contracts."""
from datetime import datetime
from typing import Annotated, Any, Literal
from pydantic import Field, field_validator, model_validator
from ..schemas import StrictModel
from ..json_values import finite_web_number, validate_web_json_numbers
from ..workspace_models import ResourceRef, ProjectCreate

NodeId = Annotated[str, Field(pattern=r'^[A-Za-z0-9-]{1,48}$')]
ParamValueType = Literal['number', 'integer', 'string', 'boolean']
GroupColor = Literal['slate', 'blue', 'amber', 'emerald', 'violet', 'rose']

class Position(StrictModel):
    x: float = Field(default=0, ge=0, le=20000, allow_inf_nan=False)
    y: float = Field(default=0, ge=0, le=20000, allow_inf_nan=False)

class Size(StrictModel):
    width: float = Field(ge=120, le=6000, allow_inf_nan=False)
    height: float = Field(ge=80, le=6000, allow_inf_nan=False)

class NodeBase(StrictModel):
    id: NodeId
    label: str = Field(default='', max_length=200)
    position: Position = Field(default_factory=Position)
    collapsed: bool = False

class InputNode(NodeBase):
    kind: Literal['input']
    layer_id: str | None = Field(default=None, max_length=128)

class ParamNode(NodeBase):
    kind: Literal['param']
    value_type: ParamValueType = 'number'
    value: bool | int | float | str | None = None

    @model_validator(mode='before')
    @classmethod
    def check_raw_value_type(cls, data):
        if not isinstance(data, dict):
            return data
        value = data.get('value')
        if value is None:
            return data
        vt = data.get('value_type', 'number')
        if vt == 'boolean':
            if not isinstance(value, bool):
                raise ValueError('布尔参数节点的值必须为布尔值')
        elif vt == 'string':
            if not isinstance(value, str) or len(value) > 4000:
                raise ValueError('文本参数节点的值必须为不超过 4000 字符的文本')
        elif vt == 'integer':
            if isinstance(value, bool) or not isinstance(value, int) or not finite_web_number(value):
                raise ValueError('整数参数节点的值必须为安全整数')
        elif vt == 'number':
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not finite_web_number(value):
                raise ValueError('数值参数节点的值必须为有限数值')
        return data

    @model_validator(mode='after')
    def check_value_matches_type(self):
        if self.value is None:
            return self
        validate_web_json_numbers(self.value)
        if self.value_type == 'boolean' and not isinstance(self.value, bool):
            raise ValueError('布尔参数节点的值必须为布尔值')
        if self.value_type == 'string' and (not isinstance(self.value, str) or len(self.value) > 4000):
            raise ValueError('文本参数节点的值必须为不超过 4000 字符的文本')
        if self.value_type == 'integer' and (isinstance(self.value, bool) or not isinstance(self.value, int)):
            raise ValueError('整数参数节点的值必须为整数')
        if self.value_type == 'number' and (isinstance(self.value, bool) or not isinstance(self.value, (int, float))):
            raise ValueError('数值参数节点的值必须为有限数值')
        return self

class ToolNode(NodeBase):
    implementation_id: str | None = Field(default=None, max_length=128)
    kind: Literal['tool']
    tool_id: str = Field(min_length=1, max_length=128)
    parameters: dict[str, Any] = Field(default_factory=dict)

    @field_validator('parameters')
    @classmethod
    def finite(cls, value):
        validate_web_json_numbers(value)
        return value

class OutputNode(NodeBase):
    kind: Literal['output']

class Edge(StrictModel):
    id: NodeId
    source: NodeId
    target: NodeId
    target_port: str = Field(min_length=1, max_length=128)

class ModelGroup(StrictModel):
    id: NodeId
    title: str = Field(default='分组', max_length=120)
    color: GroupColor = 'slate'
    position: Position = Field(default_factory=Position)
    size: Size = Field(default_factory=lambda: Size(width=420, height=280))
    note: str = Field(default='', max_length=1000)

class ModelNote(StrictModel):
    id: NodeId
    title: str = Field(default='备注', max_length=120)
    text: str = Field(default='', max_length=2000)
    color: GroupColor = 'amber'
    position: Position = Field(default_factory=Position)
    size: Size = Field(default_factory=lambda: Size(width=240, height=140))

class ModelGraph(StrictModel):
    version: Literal[1] = 1
    name: str = Field(min_length=1, max_length=200)
    nodes: list[Annotated[InputNode | ParamNode | ToolNode | OutputNode, Field(discriminator='kind')]] = Field(default_factory=list, max_length=64)
    edges: list[Edge] = Field(default_factory=list, max_length=128)
    groups: list[ModelGroup] = Field(default_factory=list, max_length=24)
    notes: list[ModelNote] = Field(default_factory=list, max_length=32)

    @field_validator('name')
    @classmethod
    def name_nonblank(cls, value):
        return ProjectCreate.nonblank(value)

class ModelSave(StrictModel):
    graph: ModelGraph
    revision: int | None = Field(default=None, ge=1, strict=True)

class ModelValidate(ModelSave):
    probe_engines: bool = Field(default=False, strict=True)

Digest = Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]
Coordinate = Annotated[float, Field(allow_inf_nan=False, strict=True)]


class MaskSignature(StrictModel):
    """One bit per cell, row-major order, most significant bit first."""
    method: Literal['binary-mask-v1']
    width: int = Field(ge=1, strict=True)
    height: int = Field(ge=1, strict=True)
    crs: str = Field(pattern=r'^(EPSG:[1-9][0-9]{0,8}|WKT-SHA256:[0-9a-f]{64})$')
    transform: tuple[Coordinate, Coordinate, Coordinate, Coordinate, Coordinate, Coordinate]
    pixel_interpretation: Literal['Area', 'Point']
    valid_count: int = Field(ge=1, strict=True)
    selected_count: int = Field(ge=0, strict=True)
    validity_sha256: Digest
    foreground_sha256: Digest

    @model_validator(mode='after')
    def check_grid(self):
        import math
        from ..raster_core import MAX_PIXELS
        a, b, _, d, e, _ = self.transform
        determinant = a * e - b * d
        if not math.isfinite(determinant) or not determinant:
            raise ValueError('无效栅格仿射变换')
        if not self.selected_count <= self.valid_count <= self.width * self.height <= MAX_PIXELS:
            raise ValueError('掩膜像元计数与网格尺寸不符')
        return self


class ReferenceOutput(StrictModel):
    node_id: NodeId
    kind: Literal['vector','raster']
    feature_count: int | None = Field(default=None, ge=0, strict=True)
    width: int | None = Field(default=None, ge=1, strict=True)
    height: int | None = Field(default=None, ge=1, strict=True)
    band1_valid_count: int | None = Field(default=None, ge=0, strict=True)
    selected_count: int | None = Field(default=None, ge=0, strict=True)
    otsu_threshold: float | None = Field(default=None, allow_inf_nan=False)
    area_km2: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    mask_signature: MaskSignature | None = None

    @model_validator(mode='after')
    def consistent_mask(self):
        sig = self.mask_signature
        if sig and (self.kind != 'raster' or self.feature_count is not None or
                    (self.width, self.height, self.band1_valid_count, self.selected_count) !=
                    (sig.width, sig.height, sig.valid_count, sig.selected_count)):
            raise ValueError('掩膜指纹与参考摘要不符')
        return self


class ResearchReference(StrictModel):
    definition_digest: Digest
    outputs: list[ReferenceOutput] = Field(min_length=1, max_length=64)


class MaskVerificationRequest(StrictModel):
    node_id: NodeId
    reference_layer_id: str | None = Field(default=None, min_length=1, max_length=128)
    expected_resource: ResourceRef | None = None
    include_difference_tiff: bool = Field(default=False, strict=True)

    @model_validator(mode='after')
    def paired_layer(self):
        if (self.reference_layer_id is None) != (self.expected_resource is None):
            raise ValueError('请选择参考图层并提供对应的数据版本')
        if self.include_difference_tiff and self.reference_layer_id is None:
            raise ValueError('导出差异栅格需要提供参考图层。')
        return self


class ModelRecord(StrictModel):
    id: str
    project_id: str
    revision: int = 1
    graph: ModelGraph
    created_at: datetime
    updated_at: datetime
    research_reference: ResearchReference | None = None
    saved_inputs: dict[NodeId, ResourceRef] | None = Field(default=None, max_length=64)


def input_snapshot(project, graph):
    """Capture only project-owned, wired layers. Incomplete drafts can still be saved."""
    resources = {layer.id: layer.resource for layer in project.layers}
    return {n.id: resources[n.layer_id] for n in graph.nodes
            if n.kind == 'input' and n.layer_id in resources}

class ModelRunCreate(StrictModel):
    model_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=1, strict=True)
    request_key: str = Field(min_length=1, max_length=128)
    # Node-only receipts remain supported for existing desktop clients.
    expected_inputs: dict[NodeId, ResourceRef] | None = Field(default=None, max_length=64)
    expected_input_digest: Digest | None = None

class EnginePlan(StrictModel):
    tool_id: str
    tool_version: str
    implementation_id: str
    selection: Literal['explicit', 'default']
    location: Literal['browser', 'gis-service']
    availability: Literal['registered', 'configured', 'workbench_required', 'runtime_checked']
    engine_version: str | None = None
    version_source: Literal['service_interpreter', 'browser_contract', 'qgis_catalog', 'arcpy_status'] | None = None
    algorithm_id: str | None = None


class EngineExecution(StrictModel):
    mode: Literal['published', 'empty_shortcut'] = 'published'
    implementation_id: str
    location: Literal['browser', 'gis-service']
    tool_version: str
    engine_version: str | None = None
    version_source: Literal['worker_interpreter', 'browser_contract', 'qgis_result', 'arcpy_result'] | None = None
    algorithm_id: str | None = None
    run_id: str
    artifact_id: str


class ModelStep(StrictModel):
    # Optional so historical records are never relabelled as observed.
    execution: EngineExecution | None = None
    cached_artifact_id: str | None = None
    id: str
    kind: str
    status: str = 'pending'
    task_id: str | None = None
    error: str | None = None
    waiting_reason: Literal['dependencies', 'capacity', 'browser', 'service'] | None = None

class ModelRun(StrictModel):
    id: str
    project_id: str
    model_id: str
    revision: int
    status: Literal['queued','running','cancelling','cancelled','succeeded','failed']
    created_at: datetime
    updated_at: datetime
    graph: ModelGraph
    order: list[str]
    tool_versions: dict[str, str]
    engine_plan: dict[str, EnginePlan] = Field(default_factory=dict)
    resolved_inputs: dict[str, ResourceRef]
    tool_inputs: dict[str, dict[str, Any]]
    steps: list[ModelStep]
    outputs: list[dict[str, Any]] = Field(default_factory=list)
    research_reference: ResearchReference | None = None
    error: str | None = None
