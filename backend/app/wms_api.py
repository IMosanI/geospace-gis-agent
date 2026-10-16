"""Project-owned read-only WMS connections and tile proxy."""
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from .workspace_api import Repo
from .project_sources import body, saved_import
from .workspace_store import canonical, now, version
from .workspace_models import LayerRecord, LayerStyle, ResourceRef
from .registry import ToolError
from .source_support import SourceError
from .wms import (WmsConnect, WmsConnection, WmsResource, WmsSelect, WmsTile,
                  WmsConnector, get_connection, get_wms_resource, get_wms_connector,
                  init_wms)

router = APIRouter(prefix='/v1/projects', tags=['Project WMS display'])


def list_connections(repo, project_id):
    repo.get_project(project_id)
    init_wms(repo)
    with repo.store._connect() as c:
        rows = c.execute('SELECT record FROM gis_wms_connections WHERE project_id=? ORDER BY rowid', (project_id,)).fetchall()
    return [WmsConnection.model_validate_json(row[0]) for row in rows]


def connect(repo, project_id, data, connector):
    repo.get_project(project_id)
    endpoint, layers = connector.discover(data.endpoint, data.version)
    record = WmsConnection(id=str(uuid4()), project_id=project_id, name=data.name, endpoint=endpoint,
                           version=data.version, layers=layers, created_at=now())
    init_wms(repo)
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        repo._project(c, project_id)
        if c.execute('SELECT COUNT(*) FROM gis_wms_connections WHERE project_id=?', (project_id,)).fetchone()[0] >= 20:
            raise ToolError('project supports at most 20 WMS connections', 413)
        c.execute('INSERT INTO gis_wms_connections VALUES (?,?,?)', (record.id, project_id, record.model_dump_json()))
    return record


def reconnect(repo, project_id, connection_id, connector):
    original = get_connection(repo, project_id, connection_id)
    if original.managed:
        from .geoserver.maps import refresh
        return refresh(repo,project_id,original)
    endpoint, layers = connector.discover(original.endpoint, original.version)
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        record = get_connection(repo, project_id, connection_id, c)
        record.layers, record.active = layers, True
        record.revision += 1
        c.execute('UPDATE gis_wms_connections SET record=? WHERE id=? AND project_id=?', (record.model_dump_json(), connection_id, project_id))
    return record


def disconnect(repo, project_id, connection_id):
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        record = get_connection(repo, project_id, connection_id, c)
        record.active = False
        record.revision += 1
        c.execute('UPDATE gis_wms_connections SET record=? WHERE id=? AND project_id=?', (record.model_dump_json(), connection_id, project_id))
    return record


def select_layer(repo, project_id, connection_id, data):
    fingerprint = version({'kind': 'wms', 'connection_id': connection_id, **data.model_dump(exclude={'request_key'})})
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        project = repo._project(c, project_id)
        previous = saved_import(repo, project_id, data.request_key, fingerprint, c)
        if previous is not None:
            return previous
        connection = get_connection(repo, project_id, connection_id, c)
        if not connection.active:
            raise ToolError('WMS connection is disconnected', 409)
        selected = next((layer for layer in connection.layers if layer.name == data.layer_name), None)
        if selected is None:
            raise ToolError('select a named layer advertised by this WMS connection', 422)
        if len(project.layers) >= 100:
            raise ToolError('project supports at most 100 layers', 413)
        definition = {'connection_id': connection.id, 'endpoint': connection.endpoint, 'wms_version': connection.version,
                      'layer_name': selected.name, 'title': selected.title, 'bounds': selected.bounds, 'crs': selected.crs,
                      'styles': selected.styles, 'kind': 'wms'}
        resource = WmsResource(id=str(uuid4()), name=data.name, version='sha256:' + version({key: value for key, value in definition.items() if key != 'connection_id'}), created_at=now(),
                               provenance={'protocol': 'WMS', 'operation': 'GetCapabilities', 'display_only': True}, **definition)
        reference = ResourceRef(kind='wms', id=resource.id, version=resource.version)
        layer = LayerRecord(id=str(uuid4()), project_id=project_id, name=data.name, resource=reference,
                            style=LayerStyle(opacity=0.7, wms={'style': ''}), created_at=now())
        c.execute('INSERT INTO gis_wms_resources VALUES (?,?,?,?)', (resource.id, project_id, connection_id, resource.model_dump_json()))
        project.layers.append(layer)
        repo._save_project(c, project)
        receipt = {'project_id': project_id, 'layer_id': layer.id, 'connection_id': connection_id,
                   'resource': reference.model_dump(mode='json'), 'descriptor': resource.model_dump(mode='json')}
        c.execute('INSERT INTO gis_source_imports VALUES (?,?,?,?)', (project_id, data.request_key, fingerprint, canonical(receipt)))
        return receipt


def tile(repo, project_id, layer_id, data, connector):
    project = repo.get_project(project_id)
    layer = next((layer for layer in project.layers if layer.id == layer_id), None)
    if layer is None or layer.resource.kind != 'wms':
        raise ToolError('WMS layer not found in this project', 404)
    if layer.resource.version != data.version:
        raise ToolError('WMS layer version changed', 409)
    resource = get_wms_resource(repo, layer.resource.id, project_id)
    connection = get_connection(repo, project_id, resource.connection_id)
    if not connection.active:
        raise ToolError('WMS connection is disconnected; reconnect to load tiles', 409)
    if connection.managed:
        from .geoserver.maps import tile as managed_tile
        return managed_tile(repo,project_id,connection,resource,data)
    return connector.tile(resource, data)


def invoke(fn, *args):
    try:
        return fn(*args)
    except (ToolError, SourceError) as error:
        raise HTTPException(error.status_code, str(error)) from None


@router.get('/{project_id}/wms/connections')
def list_route(project_id: str, repo: Repo):
    return {'connections': invoke(list_connections, repo, project_id)}


@router.post('/{project_id}/wms/connections', status_code=201)
async def connect_route(project_id: str, request: Request, repo: Repo, connector: WmsConnector = Depends(get_wms_connector)):
    data = await body(request, WmsConnect)
    return await run_in_threadpool(invoke, connect, repo, project_id, data, connector)


@router.post('/{project_id}/wms/connections/{connection_id}/reconnect')
async def reconnect_route(project_id: str, connection_id: str, repo: Repo, connector: WmsConnector = Depends(get_wms_connector)):
    return await run_in_threadpool(invoke, reconnect, repo, project_id, connection_id, connector)


@router.post('/{project_id}/wms/connections/{connection_id}/disconnect')
def disconnect_route(project_id: str, connection_id: str, repo: Repo):
    return invoke(disconnect, repo, project_id, connection_id)


@router.post('/{project_id}/wms/connections/{connection_id}/layers', status_code=201)
async def select_route(project_id: str, connection_id: str, request: Request, repo: Repo):
    data = await body(request, WmsSelect)
    return await run_in_threadpool(invoke, select_layer, repo, project_id, connection_id, data)


@router.post('/{project_id}/layers/{layer_id}/wms/tile')
async def tile_route(project_id: str, layer_id: str, request: Request, repo: Repo, connector: WmsConnector = Depends(get_wms_connector)):
    data = await body(request, WmsTile)
    png = await run_in_threadpool(invoke, tile, repo, project_id, layer_id, data, connector)
    return Response(png, media_type='image/png', headers={'Cache-Control': 'private, no-store'})
