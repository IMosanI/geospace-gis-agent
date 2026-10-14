"""Leased browser execution over the same durable GIS tasks, never Python dispatch."""
import json
import sqlite3
from pathlib import Path
from uuid import uuid4
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field
from .schemas import StrictModel, DataRef
from .registry import ToolError, get_registration, resolve_source, SourceState
from .workspace_models import ResourceRef
from .workspace_store import now, version, canonical
from .workspace_api import Repo, call

CONTRACTS = tuple(json.loads(Path(__file__).with_name(name).read_text()) for name in (
    'browser_vector_contract.json', 'browser_wasm_contract.json', 'browser_raster_contract.json'))
router = APIRouter(prefix='/v1/projects/{project_id}/tasks/{task_id}/browser', tags=['Browser task bridge'])


def engine_for(tool_id, implementation_id):
    if implementation_id is None or not implementation_id.startswith('browser-'):
        return None
    engine = next((c for c in CONTRACTS if c['id'] == implementation_id and tool_id in c['tools']), None)
    reg = get_registration(tool_id)
    if engine is None or reg is None or engine['tools'][tool_id] != reg.spec.version:
        raise ToolError('browser implementation or tool version is unsupported', 409)
    return engine


def freeze_execution(repo, c, project, request, data, reg, *, model_artifacts=()):
    engine = engine_for(request.tool_id, request.implementation_id)
    if engine is None:
        return None
    bindings = {}
    for slot in engine['slots'][request.tool_id]:
        ref = getattr(data, slot, None)
        if ref is None and request.tool_id == 'vector.query' and slot == 'source':
            ref = DataRef(kind='dataset', id=data.dataset_id) if data.dataset_id else None
        if ref is None:
            raise ToolError('browser execution requires actual resource inputs')
        layer = next((l for l in project.layers if (l.resource.kind, l.resource.id) == (ref.kind, ref.id)), None)
        if layer:
            resource = layer.resource
        elif (ref.kind, ref.id) in model_artifacts:
            if ref.kind == 'artifact':
                artifact = repo.store.get_artifact(ref.id)
                if artifact is None: raise ToolError('model intermediate resource unavailable', 409)
                resource = ResourceRef(kind=ref.kind, id=ref.id, version=version(artifact[0]))
            else:
                raise ToolError('browser model input layer was removed', 409)
        else:
            raise ToolError('browser source must belong to this project', 422)
        repo.resource_info(resource, metadata_only=True)
        bindings[slot] = {'layer_id': layer.id if layer else None, 'resource': resource.model_dump(mode='json')}
    return {'location': 'browser', 'implementation_id': engine['id'], 'engine_version': engine['version'],
            'tool_version': reg.spec.version, 'sources': bindings}


def validate_task_sources(c, repo, task):
    if not task.execution: return
    project = repo._project(c, task.project_id)
    for binding in task.execution.get('sources', {}).values():
        ref = ResourceRef.model_validate(binding['resource'])
        if binding['layer_id']:
            layer = next((l for l in project.layers if l.id == binding['layer_id']), None)
            if layer is None or layer.resource != ref:
                raise ToolError('browser task source layer or resource version changed', 409)
        else:
            if task.model_run_id is None or ref.kind != 'artifact':
                raise ToolError('browser intermediate must belong to this model run', 409)
            found = c.execute("SELECT record FROM gis_tasks WHERE project_id=? AND record IS NOT NULL AND json_extract(record,'$.model_run_id')=? AND json_extract(record,'$.artifact_id')=? AND status='succeeded'", (task.project_id, task.model_run_id, ref.id)).fetchone()
            if not found:
                raise ToolError('browser intermediate is not a successful upstream model result', 409)
        repo.resource_info(ref, metadata_only=True)


def bind_source(c, repo, project, binding, ref, *, task=None):
    if (ref.kind, ref.id) != (binding.resource.kind, binding.resource.id):
        raise ToolError('browser source binding differs from tool input', 409)
    if binding.layer_id is None:
        if task is None: raise ToolError('browser standalone input requires a project layer')
        validate_task_sources(c, repo, task)
    else:
        layer = next((l for l in project.layers if l.id == binding.layer_id), None)
        if layer is None or layer.resource != binding.resource:
            raise ToolError('browser source layer or resource version changed', 409)
    repo.resource_info(binding.resource, metadata_only=True)


def leased(c, repo, project_id, task_id, token):
    task = repo._task(c, project_id, task_id)
    if not task.execution or task.execution.get('location') != 'browser':
        raise ToolError('task is not assigned to browser execution', 409)
    row = c.execute('SELECT lease_token,lease_until FROM gis_tasks WHERE id=?', (task_id,)).fetchone()
    if task.status != 'running' or row[0] != token or row[1] is None or row[1] <= now().timestamp():
        raise ToolError('browser lease expired or task was cancelled', 409)
    engine_for(task.request.tool_id, task.request.implementation_id)
    validate_task_sources(c, repo, task)
    return task


def guard_publication(c, repo, project_id, payload, lease, fingerprint):
    task_id, token = lease
    task = repo._task(c, project_id, task_id)
    receipt = c.execute('SELECT lease_token,fingerprint FROM gis_browser_receipts WHERE task_id=?', (task_id,)).fetchone()
    if task.status == 'succeeded':
        if receipt == (token, fingerprint): return task
        raise ToolError('browser result retry does not match committed receipt', 409)
    task = leased(c, repo, project_id, task_id, token)
    expected = task.execution
    if (payload.request != task.request or payload.tool_version != expected['tool_version'] or
            payload.engine_version != expected['engine_version'] or
            canonical({k:v.model_dump(mode='json') for k,v in payload.sources.items()}) != canonical(expected['sources'])):
        raise ToolError('browser submission differs from frozen task', 409)
    return None


class Lease(StrictModel):
    lease_token: str = Field(min_length=1, max_length=128)


class Release(Lease):
    outcome: Literal['queued', 'failed', 'cancelled'] = 'queued'
    error: str | None = Field(default=None, max_length=1000)


class BrowserSubmission(Lease):
    geojson: dict | None = None
    tiff_base64: str | None = Field(default=None, max_length=2796204)
    metadata: dict | None = None


def claim(repo, project_id, task_id):
    repo.recover_leases()
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        task = repo._task(c, project_id, task_id)
        if not task.execution or task.execution.get('location') != 'browser' or task.status != 'queued':
            raise ToolError('browser task is not waiting for execution', 409)
        engine_for(task.request.tool_id, task.request.implementation_id)
        validate_task_sources(c, repo, task)
        token = str(uuid4());task.status = 'running';task.error = None;task.attempt += 1
        c.execute('UPDATE gis_tasks SET lease_token=?,lease_until=? WHERE id=?', (token, now().timestamp()+30, task_id))
        repo._save_task(c, task, 'browser workbench claimed execution')
        return {'task': task, 'lease_token': token, 'lease_seconds': 30}


def input_for(repo, project_id, task_id, token):
    from .browser_results import SourceBinding, bounded
    with repo.store._connect() as c:
        task = leased(c, repo, project_id, task_id, token)
        execution = task.execution
        publication = {'request':task.request.model_dump(mode='json'), 'tool_version':execution['tool_version'],
                       'engine_version':execution['engine_version'], 'sources':execution['sources']}
        engine = engine_for(task.request.tool_id, task.request.implementation_id)
        if engine.get('kind') != 'raster':
            reg = get_registration(task.request.tool_id);data=reg.model.model_validate(task.request.input)
            collections={};budget=[0];states={}
            for slot, binding in execution['sources'].items():
                ref=ResourceRef.model_validate(binding['resource']);descriptor, body, _ = resolve_source(repo.store, DataRef(kind=ref.kind,id=ref.id))
                bounded(body,budget,contract=engine);collections[slot]=body;states[slot]=SourceState(descriptor,body)
            if len(canonical(collections).encode()) > engine['limits']['input_bytes']:
                raise ToolError('browser total input exceeds 8 MiB',413)
            try:reg.preflight(data,states)
            except ValueError as error:raise ToolError(str(error)) from error
            computation={'tool_id':task.request.tool_id,'tool_version':execution['tool_version'],
                         'input':data.model_dump(mode='json'),'collections':collections}
        else: computation=None
    if computation is None:
        from .browser_rasters import prepare, RasterPreparation
        computation=prepare(repo,project_id,RasterPreparation.model_validate(publication),lease=(task_id,token))
    return {'engine_id':engine['id'],'engine_version':engine['version'],'publication':publication,'computation':computation}


def heartbeat(repo, project_id, task_id, token):
    with repo.store._connect() as c:
        task=repo._task(c,project_id,task_id)
        if not task.execution or task.execution.get('location')!='browser':raise ToolError('not a browser task',409)
    active=repo.heartbeat(task_id,token)
    if not active:
        repo.settle(project_id,task_id,token,'cancelled')
    return {'active':active,'task':repo.get_task(project_id,task_id)}


def release(repo, project_id, task_id, payload):
    with repo.store._connect() as c:
        task=repo._task(c,project_id,task_id)
        if not task.execution or task.execution.get('location')!='browser':raise ToolError('not a browser task',409)
    repo.settle(project_id,task_id,payload.lease_token,payload.outcome,payload.error)
    return repo.get_task(project_id,task_id)


def fallback(repo, project_id, task_id):
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE');task=repo._task(c,project_id,task_id)
        if task.status!='queued' or not task.execution or task.execution.get('location')!='browser':raise ToolError('only waiting browser tasks can switch to GIS service',409)
        validate_task_sources(c,repo,task)
        reg=get_registration(task.request.tool_id)
        if reg.spec.version!=task.execution['tool_version']:raise ToolError('tool version changed; create a new task',409)
        data=reg.model.model_validate(task.request.input)
        from .implementations import choose
        _,impl=choose(task.request.tool_id,None,reg.handler,data)
        task.error=None
        task.execution={**task.execution,'location':'gis-service','fallback_from':task.request.implementation_id,'implementation_id':impl}
        repo._save_task(c,task,'user selected GIS service fallback')
        return task


def submit(repo, project_id, task_id, payload):
    task=repo.get_task(project_id,task_id)
    if not task.execution or task.execution.get('location')!='browser':raise ToolError('not a browser task',409)
    base={'request':task.request.model_dump(mode='json'),'tool_version':task.execution['tool_version'],
          'engine_version':task.execution['engine_version'],'sources':task.execution['sources']}
    if engine_for(task.request.tool_id,task.request.implementation_id).get('kind')=='raster':
        if payload.geojson is not None or payload.tiff_base64 is None or payload.metadata is None:raise ToolError('browser raster result requires TIFF and metadata')
        from .browser_rasters import publish, RasterPublication
        model=RasterPublication.model_validate({**base,'tiff_base64':payload.tiff_base64,'metadata':payload.metadata})
    else:
        if payload.geojson is None or payload.tiff_base64 is not None or payload.metadata is not None:raise ToolError('browser vector result requires GeoJSON')
        from .browser_results import publish, BrowserResult
        model=BrowserResult.model_validate({**base,'geojson':payload.geojson})
    return publish(repo,project_id,model,lease=(task_id,payload.lease_token))


async def body(request, model, limit=8192):
    data=bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk)>limit:raise HTTPException(413,'browser task request exceeds budget')
        data.extend(chunk)
    try:return model.model_validate(json.loads(data))
    except (ValueError,UnicodeDecodeError,RecursionError):raise HTTPException(422,'invalid browser task request') from None


class Empty(StrictModel): pass


@router.post('/claim')
async def claim_route(project_id:str,task_id:str,request:Request,repo:Repo):
    await body(request,Empty)
    return await run_in_threadpool(call,claim,repo,project_id,task_id)


@router.post('/input')
async def input_route(project_id:str,task_id:str,request:Request,repo:Repo):
    payload=await body(request,Lease)
    return await run_in_threadpool(call,input_for,repo,project_id,task_id,payload.lease_token)


@router.post('/heartbeat')
async def heartbeat_route(project_id:str,task_id:str,request:Request,repo:Repo):
    payload=await body(request,Lease)
    return await run_in_threadpool(call,heartbeat,repo,project_id,task_id,payload.lease_token)


@router.post('/release')
async def release_route(project_id:str,task_id:str,request:Request,repo:Repo):
    return await run_in_threadpool(call,release,repo,project_id,task_id,await body(request,Release))


@router.post('/fallback')
async def fallback_route(project_id:str,task_id:str,request:Request,repo:Repo):
    await body(request,Empty)
    return await run_in_threadpool(call,fallback,repo,project_id,task_id)


@router.post('/result')
async def result_route(project_id:str,task_id:str,request:Request,repo:Repo):
    payload=await body(request,BrowserSubmission,9*1024*1024)
    try:return await run_in_threadpool(call,submit,repo,project_id,task_id,payload)
    except sqlite3.Error:raise HTTPException(503,'GIS resource storage unavailable') from None
