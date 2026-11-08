"""Portable, bounded processing graph and durable execution contracts."""
from datetime import datetime
from typing import Annotated, Any, Literal
from pydantic import Field, field_validator
from ..schemas import StrictModel
from ..json_values import validate_web_json_numbers
from ..workspace_models import ResourceRef, ProjectCreate

NodeId = Annotated[str, Field(pattern=r'^[A-Za-z0-9-]{1,48}$')]

class Position(StrictModel):
    x: float = Field(default=0, ge=0, le=20000, allow_inf_nan=False)
    y: float = Field(default=0, ge=0, le=20000, allow_inf_nan=False)

class NodeBase(StrictModel):
    id: NodeId
    label: str = Field(default='', max_length=200)
    position: Position = Field(default_factory=Position)

class InputNode(NodeBase):
    kind: Literal['input']
    layer_id: str | None = Field(default=None, max_length=128)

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

class ModelGraph(StrictModel):
    version: Literal[1] = 1
    name: str = Field(min_length=1, max_length=200)
    nodes: list[Annotated[InputNode | ToolNode | OutputNode, Field(discriminator='kind')]] = Field(default_factory=list, max_length=64)
    edges: list[Edge] = Field(default_factory=list, max_length=128)

    @field_validator('name')
    @classmethod
    def name_nonblank(cls, value):
        return ProjectCreate.nonblank(value)

class ModelSave(StrictModel):
    graph: ModelGraph
    revision: int | None = Field(default=None, ge=1, strict=True)

class ModelRecord(StrictModel):
    id: str
    project_id: str
    revision: int = 1
    graph: ModelGraph
    created_at: datetime
    updated_at: datetime

class ModelRunCreate(StrictModel):
    model_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=1, strict=True)
    request_key: str = Field(min_length=1, max_length=128)

class ModelStep(StrictModel):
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
    resolved_inputs: dict[str, ResourceRef]
    tool_inputs: dict[str, dict[str, Any]]
    steps: list[ModelStep]
    outputs: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None
