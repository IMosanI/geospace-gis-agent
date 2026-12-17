"""Project-owned online connections and atomic, retryable snapshot publication."""
import json
import sqlite3
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field, ValidationError

from .schemas import SourceCreate, SourceImport
from .sources import OnlineSources, SourceError, get_online_sources
from .workspace_api import Repo, call
from .workspace_models import LayerRecord, ResourceRef
from .workspace_store import canonical, now, version
from .registry import ToolError

router = APIRouter(prefix='/v1/projects', tags=['Project online sources'])


class ProjectSourceImport(SourceImport):
    request_key: str = Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9-]+$')


async def body(request, model):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 8192:
            raise HTTPException(413, 'online source request exceeds 8 KiB')
        data.extend(chunk)
    try:
        return model.model_validate(json.loads(data))
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_context=False, include_input=False)) from None
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, 'invalid online source request') from None


def owned_source(repo, project_id, source_id):
    repo.get_project(project_id)
    with repo.store._connect() as connection:
        exists = connection.execute('SELECT 1 FROM gis_project_sources WHERE project_id=? AND source_id=?', (project_id, source_id)).fetchone()
    record = repo.store.get_source(source_id) if exists else None
    if record is None:
        raise ToolError('online source not found in this project', 404)
    return record


def saved_import(repo, project_id, request_key, fingerprint, connection=None):
    def lookup(c):
        row = c.execute('SELECT request_hash,receipt FROM gis_source_imports WHERE project_id=? AND request_key=?', (project_id, request_key)).fetchone()
        if row and row[0] != fingerprint:
            raise ToolError('online import request_key belongs to different input', 409)
        return json.loads(row[1]) if row else None
    if connection is not None:
        return lookup(connection)
    with repo.store._connect() as c:
        return lookup(c)


@router.get('/{project_id}/sources')
def list_sources(project_id: str, repo: Repo):
    call(repo.get_project, project_id)
    with repo.store._connect() as connection:
        rows = connection.execute('SELECT s.record FROM sources s JOIN gis_project_sources p ON p.source_id=s.id WHERE p.project_id=? ORDER BY s.created_at DESC,s.id', (project_id,)).fetchall()
    return {'sources': [json.loads(row[0]) for row in rows]}


@router.post('/{project_id}/sources', status_code=201)
async def connect_source(project_id: str, request: Request, repo: Repo, connector: OnlineSources = Depends(get_online_sources)):
    call(repo.get_project, project_id)
    data = await body(request, SourceCreate)
    try:
        record = await run_in_threadpool(connector.discover, data)
        with repo.store._connect() as connection:
            connection.execute('BEGIN IMMEDIATE')
            repo._project(connection, project_id)
            count = connection.execute('SELECT COUNT(*) FROM gis_project_sources WHERE project_id=?', (project_id,)).fetchone()[0]
            if count >= 20:
                raise ToolError('project supports at most 20 online connections', 413)
            connection.execute('INSERT INTO sources VALUES (?,?,?)', (record.id, record.model_dump_json(), record.created_at.isoformat()))
            connection.execute('INSERT INTO gis_project_sources VALUES (?,?)', (project_id, record.id))
        return record
    except (SourceError, ToolError) as error:
        raise HTTPException(error.status_code, str(error)) from None
    except sqlite3.Error:
        raise HTTPException(503, 'online source storage unavailable') from None


def publish(repo, project_id, source_id, data, fingerprint, descriptor, collection):
    with repo.store._connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        project = repo._project(connection, project_id)
        previous = saved_import(repo, project_id, data.request_key, fingerprint, connection)
        if previous is not None:
            return previous
        if len(project.layers) >= 100:
            raise ToolError('project supports at most 100 layers', 413)
        resource = ResourceRef(kind='dataset', id=descriptor.id, version=descriptor.version)
        from .layer_styles import next_vector_style
        layer = LayerRecord(id=str(uuid4()), project_id=project_id, name=data.name, resource=resource,
                            style=next_vector_style(project.layers), created_at=now())
        repo.store._save_dataset_in(connection, descriptor, collection)
        from .workspace_store import fit_first_layer
        fit_first_layer(project, descriptor.bbox)
        project.layers.append(layer)
        repo._save_project(connection, project)
        receipt = {'project_id': project_id, 'layer_id': layer.id, 'source_id': source_id,
                   'resource': resource.model_dump(mode='json'), 'descriptor': descriptor.model_dump(mode='json')}
        connection.execute('INSERT INTO gis_source_imports VALUES (?,?,?,?)', (project_id, data.request_key, fingerprint, canonical(receipt)))
        return receipt


@router.post('/{project_id}/sources/{source_id}/import', status_code=201)
async def import_source(project_id: str, source_id: str, request: Request, repo: Repo, connector: OnlineSources = Depends(get_online_sources)):
    source = call(owned_source, repo, project_id, source_id)
    data = await body(request, ProjectSourceImport)
    fingerprint = version({'source_id': source_id, **data.model_dump(mode='json', exclude={'request_key'})})
    previous = call(saved_import, repo, project_id, data.request_key, fingerprint)
    if previous is not None:
        return previous
    try:
        descriptor, collection = await run_in_threadpool(connector.fetch, source, SourceImport.model_validate(data.model_dump(exclude={'request_key'})))
        return await run_in_threadpool(call, publish, repo, project_id, source_id, data, fingerprint, descriptor, collection)
    except SourceError as error:
        raise HTTPException(error.status_code, str(error)) from None
    except sqlite3.Error:
        raise HTTPException(503, 'online import storage unavailable') from None
