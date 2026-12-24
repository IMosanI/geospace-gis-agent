"""Publish bounded client-computed GIS results without dispatching a GIS worker."""
import json
import sqlite3
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field, field_validator

from .data import value_type
from .geometry import checked_collection, regional_crs, _coordinates
from .registry import ToolError, get_registration, resolve_source
from .schemas import DataRef, RunRecord, StrictModel
from .workspace_api import Repo, call
from .workspace_models import Identifier, LayerRecord, ResourceRef, TaskCreate, TaskRecord, task_source_snapshot
from .workspace_store import canonical, now, version

CONTRACT = json.loads(Path(__file__).with_name('browser_vector_contract.json').read_text())
CONTRACTS = {value['id']: value for value in [CONTRACT, json.loads(Path(__file__).with_name('browser_wasm_contract.json').read_text())]}
router = APIRouter(prefix='/v1/projects', tags=['Browser GIS results'])


class SourceBinding(StrictModel):
    layer_id: Identifier | None = None
    resource: ResourceRef


class BrowserResult(StrictModel):
    request: TaskCreate
    tool_version: Identifier
    engine_version: Identifier
    sources: dict[str, SourceBinding] = Field(min_length=1, max_length=2)
    geojson: dict

    @field_validator('geojson')
    @classmethod
    def finite(cls, value):
        from .json_values import validate_web_json_numbers
        validate_web_json_numbers(value)
        return value


def bounded(collection, budget, *, output=False, contract=CONTRACT):
    limit = contract['limits']
    if collection.get('type') != 'FeatureCollection' or not isinstance(collection.get('features'), list):
        raise ToolError('browser result requires a complete FeatureCollection')
    if len(collection['features']) > limit['features']:
        raise ToolError('browser feature budget exceeded', 413)
    if len(canonical(collection).encode()) > limit['output_bytes' if output else 'input_bytes']:
        raise ToolError('browser GeoJSON exceeds 8 MiB', 413)
    for feature in collection['features']:
        if not isinstance(feature, dict) or not isinstance(feature.get('geometry'), dict):
            raise ToolError('browser result contains invalid features')
        for _ in _coordinates(feature['geometry'].get('coordinates')):
            budget[0] += 1
            if budget[0] > limit['vertices']:
                raise ToolError('browser vertex budget exceeded', 413)


def publish(repo, project_id, payload, *, lease=None):
    request = payload.request
    registration = get_registration(request.tool_id)
    contract = CONTRACTS.get(request.implementation_id)
    if (contract is None or payload.engine_version != contract['version'] or
            contract['tools'].get(request.tool_id) != payload.tool_version or
            registration is None or registration.spec.version != payload.tool_version):
        raise ToolError('browser engine or tool contract is unsupported', 409)
    data = registration.model.model_validate(request.input)
    slots = registration.reference_slots
    refs = {slot: getattr(data, slot, None) for slot in slots}
    if request.tool_id == 'vector.query' and refs['source'] is None:
        refs['source'] = DataRef(kind='dataset', id=data.dataset_id)
    if set(payload.sources) != set(slots) or any(ref is None for ref in refs.values()):
        raise ToolError('browser tools require exact source layer bindings')
    fingerprint = version(payload.model_dump(mode='json'))
    with repo.store._connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        project = repo._project(connection, project_id)
        from .browser_tasks import guard_publication, bind_source
        if lease:
            committed=guard_publication(connection,repo,project_id,payload,lease,fingerprint)
            if committed:return committed
        previous = connection.execute('SELECT request_hash,record FROM gis_tasks WHERE project_id=? AND request_key=?',
                                      (project_id, request.request_key)).fetchone()
        if previous and not lease:
            if previous[0] != fingerprint:
                raise ToolError('request_key already belongs to different input', 409)
            return TaskRecord.model_validate_json(previous[1])
        if not lease:
            from .extensions import require_tool
            require_tool(request.tool_id, repo.store, connection=connection, implementation_id=request.implementation_id)
        leased_task=repo._task(connection,project_id,lease[0]) if lease else None
        if (leased_task is None or leased_task.publish_layer) and len(project.layers) >= 100:
            raise ToolError('project supports at most 100 layers', 413)
        sources, bodies, descriptors = [], {}, {}
        budget = [0]
        for slot, ref in refs.items():
            binding = payload.sources[slot]
            bind_source(connection,repo,project,binding,ref,task=leased_task)
            descriptor, body, origin = resolve_source(repo.store, ref)
            bounded(body, budget, contract=contract)
            sources.append({**origin, 'resource_version': binding.resource.version, 'layer_id': binding.layer_id})
            bodies[slot], descriptors[slot] = body, descriptor
        if len(canonical(bodies).encode()) > contract['limits']['input_bytes']:
            raise ToolError('browser total input exceeds 8 MiB', 413)
        if request.tool_id == 'vector.buffer':
            regional_crs(bodies['source'], data.distance * (1000 if data.unit == 'km' else 1))
        elif request.tool_id == 'vector.intersection':
            if any(f['geometry']['type'] not in ('Polygon', 'MultiPolygon') for f in bodies['right']['features']):
                raise ToolError('right reference must contain polygon masks')
            if any(len(p) != 2 for body in bodies.values() for f in body['features'] for p in _coordinates(f['geometry']['coordinates'])):
                raise ToolError('browser intersection requires 2D inputs; use the GIS service for altitude preservation')
        elif request.tool_id == 'vector.query' and data.field is not None:
            values = [f['properties'][data.field] for f in bodies['source']['features'] if f['properties'] and data.field in f['properties']]
            if not values:
                raise ToolError('unknown field in browser query')
            required = 'number' if data.operator in ('gt', 'gte', 'lt', 'lte') else 'string' if data.operator == 'contains' else None
            if required and not any(value_type(value) == required for value in values):
                raise ToolError('query operator is incompatible with the source field')
        if request.tool_id in ('vector.centroid', 'vector.convex_hull', 'vector.envelope', 'vector.explode', 'vector.dissolve', 'vector.difference', 'vector.simplify_degrees', 'vector.vertices'):
            from .registry import SourceState
            try:
                registration.preflight(data, {slot: SourceState(descriptors[slot], body) for slot, body in bodies.items()})
            except ValueError as error:
                raise ToolError(str(error)) from error
        artifact = deepcopy(payload.geojson)
        bounded(artifact, [0], output=True, contract=contract)
        try:
            artifact = checked_collection(artifact)
        except ValueError as error:
            raise ToolError(str(error)) from error
        if request.tool_id == 'vector.buffer' and any(f['geometry']['type'] not in ('Polygon', 'MultiPolygon') for f in artifact['features']):
            raise ToolError('browser buffer must produce polygon geometries')
        if request.tool_id.startswith('vector.') and payload.tool_version == '1.0.0':
            from .builtin_modules.vector_operations import validate_source
            try:
                validate_source(artifact, request.tool_id in ('vector.dissolve', 'vector.difference', 'vector.convex_hull', 'vector.envelope'))
            except ValueError as error:
                raise ToolError(str(error)) from error
            allowed = {'LineString','MultiLineString'} if request.tool_id=='vector.simplify_degrees' else {'Point'} if request.tool_id in ('vector.centroid','vector.vertices') else {'Polygon'} if request.tool_id in ('vector.convex_hull', 'vector.envelope') else {'Point', 'LineString', 'Polygon'} if request.tool_id == 'vector.explode' else {'Polygon', 'MultiPolygon'}
            if any(f['geometry']['type'] not in allowed for f in artifact['features']):
                raise ToolError('browser output geometry violates the tool contract')
            count, source_features = len(artifact['features']), bodies['source']['features']
            expected = len(source_features)
            if request.tool_id in ('vector.convex_hull', 'vector.envelope', 'vector.dissolve'):
                expected = int(bool(source_features))
            elif request.tool_id == 'vector.explode':
                expected = sum(len(f['geometry']['coordinates']) if f['geometry']['type'].startswith('Multi') else 1 for f in source_features)
            elif request.tool_id == 'vector.vertices':
                expected = sum(1 for f in source_features for _ in _coordinates(f['geometry']['coordinates']))
            if (request.tool_id == 'vector.difference' and count > expected or
                    request.tool_id != 'vector.difference' and count != expected):
                raise ToolError('browser output feature count violates the tool contract')
        task = save_browser_output(connection, repo, project, payload, registration, contract, fingerprint, artifact, sources, lease=lease)
    return task


def save_browser_output(connection, repo, project, payload, registration, contract, fingerprint, artifact, sources, *, raster=None, lease=None):
    request = payload.request
    metadata = artifact.setdefault('metadata', {})
    if not isinstance(metadata, dict):
        raise ToolError('browser result metadata must be an object')
    metadata['execution'] = {'implementation_id': contract['id'], 'engine_version': contract['version'],
                             'location': 'browser', 'validation': contract['publication'],
                             'tool_version': registration.spec.version, 'sources': sources}
    metadata['execution']['libraries'] = contract['libraries']
    if 'asset' in contract:
        metadata['execution']['engine_asset_sha256'] = contract['asset']['sha256']
    artifact_id, run_id, task_id = str(uuid4()), str(uuid4()), str(uuid4())
    record = RunRecord(id=run_id, status='succeeded', tool_id=request.tool_id, tool_version=registration.spec.version,
                       implementation_id=contract['id'], artifact_id=artifact_id, created_at=now(),
                       context=request.context, prompt=request.prompt, input=request.input, sources=sources)
    layer = LayerRecord(id=str(uuid4()), project_id=project.id,
                        name=request.output_name or registration.spec.name,
                        resource=ResourceRef(kind='artifact', id=artifact_id, version=version(artifact)), created_at=now())
    if artifact.get('type') in ('Feature', 'FeatureCollection'):
        from .layer_styles import next_vector_style
        layer.style = next_vector_style(project.layers)
    if lease:
        task=repo._task(connection,project.id,lease[0])
        task.status='succeeded';task.run_id=run_id;task.artifact_id=artifact_id;task.error=None
        task.output_layer_id=layer.id if task.publish_layer else None
    else:
        task = TaskRecord(source_snapshot=task_source_snapshot(project, request), tool_version=registration.spec.version,
                          id=task_id, project_id=project.id, request=request, status='succeeded',
                          created_at=now(), updated_at=now(), attempt=1, run_id=run_id,
                          artifact_id=artifact_id, output_layer_id=layer.id)
    repo.store._save_run_in(connection, record, artifact, registration.spec.output_media_type, raster=raster)
    if lease:
        connection.execute('INSERT INTO gis_browser_receipts VALUES (?,?,?)',(task.id,lease[1],fingerprint))
    else:
        connection.execute('INSERT INTO gis_tasks(id,project_id,request_key,request_hash,status,record) VALUES (?,?,?,?,?,?)',
                           (task.id, project.id, request.request_key, fingerprint, task.status, task.model_dump_json()))
    if task.publish_layer:
        project.layers.append(layer)
        repo._save_project(connection, project)
    repo._save_task(connection, task, 'browser result structurally validated and published; not server-recomputed')
    return task


@router.post('/{project_id}/browser-results', status_code=201)
async def browser_result(project_id: str, request: Request, repo: Repo):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 9 * 1024 * 1024:
            raise HTTPException(413, 'browser publication exceeds 9 MiB')
        body.extend(chunk)
    try:
        payload = BrowserResult.model_validate(json.loads(body))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise HTTPException(422, 'invalid browser result request') from None
    try:
        return await run_in_threadpool(call, publish, repo, project_id, payload)
    except sqlite3.Error:
        raise HTTPException(503, 'GIS resource storage unavailable') from None

