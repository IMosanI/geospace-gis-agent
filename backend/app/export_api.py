"""HTTP endpoints for multi-format spatial export and stateless conversion."""
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import ValidationError

from . import file_resources, format_conversion
from .registry import ToolError
from .store import Store, get_store
from .workspace_store import WorkspaceStore
from .workspace_models import ResourceRef


class ProjectLayerExport(format_conversion.LayerExportRequest):
    expected_resource: ResourceRef | None = None


router = APIRouter(tags=['Format conversion'])


async def _json_body(request: Request, model, *, max_bytes: int = 64 * 1024):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > max_bytes:
            raise HTTPException(413, 'request exceeds size limit')
        body.extend(chunk)
    try:
        return model.model_validate(json.loads(body or b'{}'))
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_context=False, include_input=False)) from error
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, 'request must contain valid JSON') from None


def _binary_response(converted: format_conversion.ConvertedFile) -> Response:
    return Response(converted.data, media_type=converted.media_type, headers=converted.headers)


async def _run_conversion(fn, *args, **kwargs) -> Response:
    try:
        converted = await run_in_threadpool(fn, *args, **kwargs)
        return _binary_response(converted)
    except ToolError as error:
        raise HTTPException(error.status_code, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get('/v1/formats')
def list_formats():
    return format_conversion.supported_formats()


@router.post('/v1/datasets/{dataset_id}/export')
async def export_dataset(dataset_id: str, request: Request, store: Store = Depends(get_store)):
    params = await _json_body(request, format_conversion.VectorExportRequest)
    dataset = store.get_dataset(dataset_id)
    if dataset is None:
        raise HTTPException(404, 'dataset not found')
    descriptor, collection = dataset
    return await _run_conversion(
        format_conversion.export_vector,
        collection,
        params,
        default_name=descriptor.name,
    )


@router.post('/v1/rasters/{raster_id}/export')
async def export_raster_endpoint(raster_id: str, request: Request, store: Store = Depends(get_store)):
    params = await _json_body(request, format_conversion.RasterExportRequest)
    raster = store.get_raster(raster_id)
    if raster is None:
        raise HTTPException(404, 'raster not found')
    descriptor, blob = raster
    return await _run_conversion(
        format_conversion.export_raster,
        descriptor,
        blob,
        params,
        default_name=descriptor.name,
    )


def _export_artifact_sync(store: Store, artifact_id: str, params: format_conversion.LayerExportRequest, default_name: str | None = None):
    stored = store.get_artifact(artifact_id)
    if stored is None:
        raise ToolError('artifact not found', 404)
    artifact, _media_type = stored
    kind = artifact.get('type')
    if kind == 'FeatureCollection':
        return format_conversion.export_vector(
            artifact,
            params.to_vector_request(),
            default_name=default_name or artifact.get('metadata', {}).get('name') or 'layer',
        )
    if kind == 'RasterResult' and isinstance(artifact.get('raster'), dict) and artifact['raster'].get('id'):
        raster = store.get_raster(artifact['raster']['id'])
        if raster is None:
            raise ToolError('artifact raster pixels not found', 404)
        descriptor, blob = raster
        return format_conversion.export_raster(
            descriptor,
            blob,
            params.to_raster_request(),
            default_name=default_name or descriptor.name,
        )
    raise ToolError('仅支持导出矢量 FeatureCollection 或栅格 RasterResult 成果', 422)


@router.post('/v1/artifacts/{artifact_id}/export')
async def export_artifact(artifact_id: str, request: Request, store: Store = Depends(get_store)):
    params = await _json_body(request, format_conversion.LayerExportRequest)
    return await _run_conversion(_export_artifact_sync, store, artifact_id, params)


def _export_layer_sync(store: Store, project_id: str, layer_id: str, params: ProjectLayerExport):
    repo = WorkspaceStore(store)
    project = repo.get_project(project_id)
    layer = next((item for item in project.layers if item.id == layer_id), None)
    if layer is None:
        raise ToolError('layer not found', 404)
    ref = layer.resource
    if params.expected_resource is not None and params.expected_resource != ref:
        raise ToolError('导出前图层已更换数据源，请重新选择图层',409)
    if ref.kind == 'wms':
        raise ToolError('WMS 在线服务图层仅用于显示，不支持格式导出', 422)
    if ref.kind == 'dataset':
        dataset = store.get_dataset(ref.id)
        if dataset is None:
            raise ToolError('layer dataset not found', 404)
        return format_conversion.export_vector(
            dataset[1],
            params.to_vector_request(),
            default_name=layer.name,
        )
    if ref.kind == 'raster':
        raster = store.get_raster(ref.id)
        if raster is None:
            raise ToolError('layer raster not found', 404)
        return format_conversion.export_raster(
            raster[0],
            raster[1],
            params.to_raster_request(),
            default_name=layer.name,
        )
    if ref.kind == 'artifact':
        return _export_artifact_sync(store, ref.id, params, default_name=layer.name)
    raise ToolError(f'不支持导出资源类型 "{ref.kind}"', 422)


@router.post('/v1/projects/{project_id}/layers/{layer_id}/export')
async def export_project_layer(project_id: str, layer_id: str, request: Request, store: Store = Depends(get_store)):
    params = await _json_body(request, ProjectLayerExport)
    return await _run_conversion(_export_layer_sync, store, project_id, layer_id, params)


@router.post('/v1/files/convert')
async def convert_file(request: Request):
    params = await _json_body(
        request,
        format_conversion.FileConvertRequest,
        max_bytes=file_resources.MAX_REQUEST_BYTES,
    )
    return await _run_conversion(format_conversion.convert_uploaded_file, params)
