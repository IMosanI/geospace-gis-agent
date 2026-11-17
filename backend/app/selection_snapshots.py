"""Immutable, project-owned selection inputs shared by export and every engine."""
from copy import deepcopy
import json
from uuid import uuid4
from pydantic import Field, field_validator, model_validator
from .schemas import StrictModel
from .workspace_models import ResourceRef, LayerRecord, Name
from .workspace_store import canonical, now, version
from .layer_styles import next_vector_style
from .data import describe_collection
from .geometry import checked_collection
from .registry import ToolError


class SelectionSnapshot(StrictModel):
    request_key: str = Field(min_length=1, max_length=128)
    expected_resource: ResourceRef
    indices: list[int] = Field(min_length=1, max_length=10000)
    name: Name
    visible: bool = Field(default=True, strict=True)

    @field_validator('indices', mode='before')
    @classmethod
    def strict_indices(cls, value):
        if not isinstance(value, list) or any(type(index) is not int or not 0 <= index < 10000 for index in value):
            raise ValueError('选择索引必须为 0～9999 的整数')
        return value

    @field_validator('name')
    @classmethod
    def nonblank(cls, value):
        if not value.strip(): raise ValueError('请输入图层名称')
        return value.strip()

    @model_validator(mode='after')
    def distinct(self):
        if len(set(self.indices)) != len(self.indices): raise ValueError('选择索引不能重复')
        self.indices = sorted(self.indices)
        return self


def create_snapshot(repo, project_id, layer_id, request):
    fingerprint = version({'layer_id': layer_id, **request.model_dump(mode='json', exclude={'request_key'})})
    with repo.store._connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        connection.execute('CREATE TABLE IF NOT EXISTS gis_selection_snapshots (project_id TEXT, request_key TEXT, request_hash TEXT, receipt TEXT, PRIMARY KEY(project_id,request_key))')
        project = repo._project(connection, project_id)
        saved = connection.execute('SELECT request_hash,receipt FROM gis_selection_snapshots WHERE project_id=? AND request_key=?', (project_id, request.request_key)).fetchone()
        if saved:
            if saved[0] != fingerprint: raise ToolError('请求标识已用于其他选择内容', 409)
            return json.loads(saved[1])
        layer = next((item for item in project.layers if item.id == layer_id), None)
        if layer is None: raise ToolError('layer not found in project', 404)
        if layer.resource != request.expected_resource: raise ToolError('源图层数据已变化，请重新选择要素', 409)
        if len(project.layers) >= 100: raise ToolError('project supports at most 100 layers', 413)
        content = repo.layer_content(project_id, layer_id)
        if content['kind'] != 'vector': raise ToolError('选择快照仅支持矢量图层')
        features = content['geojson']['features']
        if request.indices[-1] >= len(features): raise ToolError('选择索引超出源图层范围')
        origin = {'kind': 'selection_snapshot', 'project_id': project_id, 'layer_id': layer_id,
                  'parent': layer.resource.model_dump(mode='json'), 'source_indices': request.indices,
                  'source_count': len(features), 'selected_count': len(request.indices), 'created_at': now().isoformat()}
        collection = {'type': 'FeatureCollection', 'features': [deepcopy(features[index]) for index in request.indices], 'metadata': {'origin': origin}}
        try:
            collection = checked_collection(collection)
            descriptor = describe_collection(request.name, collection).model_copy(update={'provenance': origin})
        except ValueError as error: raise ToolError(str(error)) from error
        resource = ResourceRef(kind='dataset', id=descriptor.id, version=descriptor.version)
        output = LayerRecord(id=str(uuid4()), project_id=project_id, name=request.name, resource=resource,
                             visible=request.visible, style=next_vector_style(project.layers), created_at=now())
        repo.store._save_dataset_in(connection, descriptor, collection)
        project.layers.append(output); repo._save_project(connection, project)
        receipt = {'project_id': project_id, 'layer_id': output.id, 'resource': resource.model_dump(mode='json'),
                   'selected_count': len(request.indices), 'source_indices': request.indices, 'descriptor': descriptor.model_dump(mode='json')}
        connection.execute('INSERT INTO gis_selection_snapshots VALUES (?,?,?,?)', (project_id, request.request_key, fingerprint, canonical(receipt)))
        return receipt
