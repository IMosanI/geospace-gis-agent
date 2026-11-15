"""Version-checked copy-on-write vector edits; original datasets and task outputs remain immutable."""
from copy import deepcopy
import json
from typing import Any
from pydantic import Field, model_validator
from .schemas import StrictModel
from .workspace_models import ResourceRef
from .workspace_store import version, canonical, now
from .registry import ToolError
from .geometry import checked_collection
from .data import describe_collection


class FeatureChange(StrictModel):
    index: int = Field(ge=0, le=9999, strict=True)
    feature: dict[str, Any] | None


class FeatureEdit(StrictModel):
    request_key: str = Field(min_length=1,max_length=128)
    expected_resource: ResourceRef
    changes: list[FeatureChange] = Field(min_length=1,max_length=1000)

    @model_validator(mode='after')
    def unique_indices(self):
        if len({v.index for v in self.changes}) != len(self.changes): raise ValueError('要素序号不能重复')
        return self


def save_edits(repo, project_id, layer_id, request):
    fingerprint=version({'layer_id':layer_id,**request.model_dump(mode='json',exclude={'request_key'})})
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('CREATE TABLE IF NOT EXISTS gis_feature_edits (project_id TEXT, request_key TEXT, request_hash TEXT, receipt TEXT, PRIMARY KEY(project_id,request_key))')
        project=repo._project(c,project_id)
        layer=next((l for l in project.layers if l.id==layer_id),None)
        if layer is None: raise ToolError('layer not found in project',404)
        saved=c.execute('SELECT request_hash,receipt FROM gis_feature_edits WHERE project_id=? AND request_key=?',(project_id,request.request_key)).fetchone()
        if saved:
            if saved[0]!=fingerprint: raise ToolError('编辑请求标识已用于其他内容',409)
            return json.loads(saved[1])
        if layer.resource!=request.expected_resource: raise ToolError('图层数据已变化，请重新载入后编辑',409)
        content=repo.layer_content(project_id,layer_id)
        if content['kind']!='vector': raise ToolError('仅支持编辑矢量要素')
        collection=deepcopy(content['geojson']);features=collection['features']
        changes={v.index:v.feature for v in request.changes}
        if max(changes)>=len(features): raise ToolError('要素序号超出图层范围')
        for index,feature in changes.items():
            if feature is not None:
                if feature.get('id')!=features[index].get('id'): raise ToolError('编辑不能改变原要素 ID')
                feature.pop('bbox',None)
        collection['features']=[changes.get(i,f) for i,f in enumerate(features) if i not in changes or changes[i] is not None]
        collection.pop('bbox',None)
        origin={'kind':'feature_edit','parent':layer.resource.model_dump(mode='json'),'project_id':project_id,'layer_id':layer_id,
                'changed_indices':sorted(changes),'created_at':now().isoformat()}
        collection['metadata']={'origin':origin}
        try:
            collection=checked_collection(collection)
            if layer.style.classification:
                from .vector_style import validate_classification
                validate_classification(collection,layer.style.classification)
            descriptor=describe_collection(layer.name,collection).model_copy(update={'provenance':origin})
        except ValueError as error: raise ToolError(str(error)) from error
        repo.store._save_dataset_in(c,descriptor,collection)
        layer.resource=ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)
        layer.source_revision+=1
        repo._save_project(c,project)
        receipt={'project_id':project_id,'layer_id':layer_id,'resource':layer.resource.model_dump(mode='json'),'changed_count':len(changes)}
        c.execute('INSERT INTO gis_feature_edits VALUES (?,?,?,?)',(project_id,request.request_key,fingerprint,canonical(receipt)))
        return receipt
