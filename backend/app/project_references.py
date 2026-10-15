"""Compact, version checked project references; independent of the Agent host."""
from typing import Literal

from fastapi import APIRouter, HTTPException

from .schemas import StrictModel
from .workspace_api import Repo, call
from .workspace_models import Identifier
from .workspace_store import version
from .layer_resources import availability, require_available

router = APIRouter(prefix='/v1/projects', tags=['Project references'])


class ReferenceSelection(StrictModel):
    type: Literal['layer', 'task']
    id: Identifier
    version: Identifier


def layer_reference_version(layer):
    return (version({'resource': layer.resource.model_dump(mode='json'), 'source_revision': layer.source_revision})
            if layer.source_revision else layer.resource.version)


def layer_reference(repo, project_id, layer):
    # Dataset/raster catalog reads need no feature geometry or image BLOB.
    ref = layer.resource
    require_available(repo, layer)
    info = repo.resource_info(ref, metadata_only=True)
    descriptor, kind = info['descriptor'], info['kind']
    metadata = {key: descriptor[key] for key in ('crs', 'original_crs', 'source_crs', 'feature_count', 'geometry_types', 'bbox', 'bounds', 'width', 'height', 'count', 'dtype', 'nodata', 'byte_size', 'role', 'endpoint', 'wms_version', 'layer_name', 'styles') if key in descriptor}
    if kind == 'vector':
        metadata['crs'] = 'EPSG:4326'  # Canonical vector storage contract.
    elif kind == 'wms':
        metadata['offered_crs'] = descriptor.get('crs', [])[:32]
        metadata['crs'] = 'EPSG:3857'
        metadata['display_only'] = True
    provenance = descriptor.get('provenance') or {}
    metadata['provenance'] = {key: provenance[key] for key in ('kind', 'filename', 'source_sha256', 'source_crs', 'source_crs_override') if key in provenance}
    for key in ('fields', 'bands'):
        if key in descriptor:
            metadata[key] = descriptor[key][:32]
            metadata[key + '_truncated'] = len(descriptor[key]) > 32
    source = descriptor.get('source')
    if source:
        metadata['source'] = {key: source[key] for key in ('kind', 'source_id', 'collection_id', 'query_bbox', 'feature_count', 'page_count', 'complete', 'fetched_at') if key in source}
    return {'project_id': project_id, 'type': 'layer', 'id': layer.id, 'version': layer_reference_version(layer),
            'name': layer.name, 'kind': kind, 'resource': ref.model_dump(mode='json'), 'metadata': metadata}


def task_reference(project_id, task):
    return {'project_id': project_id, 'type': 'task', 'id': task.id,
            'version': version({'artifact_id': task.artifact_id, 'run_id': task.run_id}),
            'name': task.request.output_name or task.request.tool_id, 'kind': 'result',
            'task_id': task.id, 'artifact_id': task.artifact_id, 'tool_id': task.request.tool_id,
            'status': task.status, 'output_layer_id': task.output_layer_id}


@router.get('/{project_id}/references')
def references(project_id: str, repo: Repo):
    project = call(repo.get_project, project_id)
    layers, unavailable = [], []
    for layer in project.layers:
        status = call(availability, repo, layer)
        if status['status'] == 'ready':
            layers.append(call(layer_reference, repo, project_id, layer))
        else:
            unavailable.append({'id': layer.id, 'name': layer.name, **status})
    # Limit completed task references, even for projects with long histories.
    with repo.store._connect() as connection:
        rows = connection.execute("SELECT record FROM gis_tasks WHERE project_id=? AND status='succeeded' ORDER BY rowid DESC LIMIT 101", (project_id,)).fetchall()
    from .workspace_models import TaskRecord
    tasks = [TaskRecord.model_validate_json(row[0]) for row in rows[:100]]
    results = [task_reference(project_id, task) for task in tasks if task.artifact_id]
    return {'project_id': project.id, 'project_revision': project.revision,
            'references': layers + results, 'unavailable': unavailable, 'truncated': len(rows) > 100}


@router.post('/{project_id}/references/resolve')
def resolve_reference(project_id: str, selection: ReferenceSelection, repo: Repo):
    project = call(repo.get_project, project_id)
    if selection.type == 'layer':
        layer = next((item for item in project.layers if item.id == selection.id), None)
        if layer is None:
            raise HTTPException(404, 'referenced layer was removed or belongs to another project')
        if layer_reference_version(layer) != selection.version:
            raise HTTPException(409, 'referenced layer version changed; select it again')
        return call(layer_reference, repo, project_id, layer)
    task = call(repo.get_task, project_id, selection.id)
    result = task_reference(project_id, task)
    if task.status != 'succeeded' or not task.artifact_id or result['version'] != selection.version:
        raise HTTPException(409, 'referenced task result changed or is not ready')
    return result
