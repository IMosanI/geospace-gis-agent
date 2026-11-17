"""Typed cell and field edits. Every change is atomic and undoable."""
from copy import deepcopy
import json
from typing import Annotated, Literal
from pydantic import Field, JsonValue, TypeAdapter, field_validator
from .schemas import StrictModel
from .workspace_models import ResourceRef
from .workspace_store import version, canonical, now
from .registry import ToolError
from . import attribute_history


class EditBase(StrictModel):
    request_key: str = Field(min_length=1, max_length=128)
    expected_resource: ResourceRef


class FieldEdit(EditBase):
    field: str = Field(min_length=1, max_length=100)

    @field_validator('field', check_fields=False)
    @classmethod
    def valid_name(cls, value):
        if value != value.strip() or any(ord(char) < 32 for char in value): raise ValueError('字段名不能有首尾空格或控制字符')
        return value


class CellEdit(FieldEdit):
    operation: Literal['cell']
    index: int = Field(ge=0, le=9999, strict=True)
    value: JsonValue

    @field_validator('value')
    @classmethod
    def finite_json(cls, value):
        json.dumps(value, allow_nan=False)
        return value


class RenameField(FieldEdit):
    operation: Literal['rename']
    name: str = Field(min_length=1, max_length=100)
    _name = field_validator('name')(FieldEdit.valid_name.__func__)


class DeleteField(FieldEdit):
    operation: Literal['delete']


class HistoryEdit(EditBase):
    operation: Literal['undo', 'redo']


Request = TypeAdapter(Annotated[CellEdit | RenameField | DeleteField | HistoryEdit, Field(discriminator='operation')])


def edit_attributes(repo, project_id, layer_id, request):
    fingerprint = version({'layer_id': layer_id, **request.model_dump(mode='json', exclude={'request_key'})})
    with repo.store._connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        project = repo._project(connection, project_id)
        layer = next((item for item in project.layers if item.id == layer_id), None)
        if layer is None: raise ToolError('layer not found in project', 404)
        connection.execute('CREATE TABLE IF NOT EXISTS gis_attribute_edits (project_id TEXT, request_key TEXT, request_hash TEXT, receipt TEXT, PRIMARY KEY(project_id,request_key))')
        saved = connection.execute('SELECT request_hash,receipt FROM gis_attribute_edits WHERE project_id=? AND request_key=?', (project_id, request.request_key)).fetchone()
        if saved:
            if saved[0] != fingerprint: raise ToolError('属性请求标识已用于其他内容', 409)
            return json.loads(saved[1])
        if layer.resource != request.expected_resource: raise ToolError('图层数据已变化，请重新载入后编辑属性', 409)
        if request.operation in ('undo', 'redo'):
            receipt = attribute_history.restore(repo, connection, project, layer, request.operation)
        else:
            content = repo.layer_content(project_id, layer_id)
            if content['kind'] != 'vector': raise ToolError('仅支持矢量属性编辑')
            collection = deepcopy(content['geojson']); features = collection['features']
            fields = {name for item in features for name in (item.get('properties') or {})}
            if request.field not in fields: raise ToolError('字段不存在')
            style = layer.style.model_copy(deep=True)
            if request.operation == 'cell':
                if request.index >= len(features): raise ToolError('要素序号超出范围')
                item = features[request.index]
                item['properties'] = {**(item.get('properties') or {}), request.field: request.value}
                label = '编辑单元格：'+request.field
            elif request.operation == 'rename':
                if request.name in fields: raise ToolError('新字段名已存在')
                for item in features:
                    if item.get('properties') is not None:
                        item['properties'] = {request.name if name == request.field else name: value for name, value in item['properties'].items()}
                if style.classification and style.classification.field == request.field:
                    style.classification = style.classification.model_copy(update={'field': request.name})
                label = '重命名字段：'+request.field+' → '+request.name
            else:
                for item in features:
                    if item.get('properties') is not None: item['properties'].pop(request.field, None)
                if style.classification and style.classification.field == request.field: style.classification = None
                label = '删除字段：'+request.field
            origin = {'kind': 'attribute_edit', 'operation': request.operation, 'parent': layer.resource.model_dump(mode='json'),
                      'field': request.field, 'project_id': project_id, 'layer_id': layer_id, 'created_at': now().isoformat()}
            receipt = attribute_history.commit(repo, connection, project, layer, collection, origin, label, style=style)
        connection.execute('INSERT INTO gis_attribute_edits VALUES (?,?,?,?)', (project_id, request.request_key, fingerprint, canonical(receipt)))
        return receipt
