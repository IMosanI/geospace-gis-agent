"""Bounded resource snapshots and structural publication, without GIS dispatch."""
import base64
import json
import math
import sqlite3
import struct
from copy import deepcopy
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field, field_validator
from pyproj import CRS
from rasterio.errors import RasterioError

from .browser_results import SourceBinding, save_browser_output
from .json_values import validate_web_json_numbers, finite_web_number
from .raster_core import opened, band_values, describe, checked_tiff_blocks
from .raster_tools import insar_details
from .registry import ToolError, get_registration, resolve_raster, SourceState
from .schemas import StrictModel
from .spectral_tools import ROLES, BAND_DIAGNOSTIC_KEYS, index_band_diagnostics
from .workspace_api import Repo, call
from .workspace_models import TaskCreate, TaskRecord
from .workspace_store import version, canonical

CONTRACT = json.loads(Path(__file__).with_name('browser_raster_contract.json').read_text())
router = APIRouter(prefix='/v1/projects', tags=['Browser rasters'])


class RasterPreparation(StrictModel):
    request: TaskCreate
    tool_version: str = Field(max_length=128)
    engine_version: str = Field(max_length=128)
    sources: dict[str, SourceBinding] = Field(min_length=1, max_length=1)


class RasterPublication(RasterPreparation):
    tiff_base64: str = Field(max_length=2796204)
    metadata: dict

    @field_validator('metadata')
    @classmethod
    def finite(cls, value):
        validate_web_json_numbers(value)
        return value


def registration_for(payload):
    request = payload.request
    registration = get_registration(request.tool_id)
    if (request.implementation_id != CONTRACT['id'] or payload.engine_version != CONTRACT['version'] or
            CONTRACT['tools'].get(request.tool_id) != payload.tool_version or registration is None or registration.spec.version != payload.tool_version):
        raise ToolError('browser raster engine or tool version is unsupported', 409)
    data = registration.model.model_validate(request.input)
    if set(payload.sources) != {'source'}:
        raise ToolError('browser raster requires exactly one source binding')
    return registration, data


def bound_source(connection, repo, project_id, payload, data, *, lease=None):
    project = repo._project(connection, project_id)
    binding = payload.sources['source']
    from .browser_tasks import bind_source, leased
    task=leased(connection,repo,project_id,lease[0],lease[1]) if lease else None
    bind_source(connection,repo,project,binding,data.source,task=task)
    descriptor, blob, origin = resolve_raster(repo.store, data.source)
    return project, descriptor, blob, {**origin, 'resource_version': binding.resource.version, 'layer_id': binding.layer_id}


def grid_for(descriptor):
    width, height = descriptor.width, descriptor.height
    if width * height > CONTRACT['limits']['pixels'] or max(width, height) > CONTRACT['limits']['dimension']:
        raise ToolError('浏览器分析最多262,144像元；请先裁剪或选择GIS服务', 413)
    crs = CRS.from_user_input(descriptor.crs)
    epsg = crs.to_epsg()
    a, b, c, d, e, f = descriptor.transform
    if (epsg is None or not 1 <= epsg <= 65535 or not (crs.is_projected or crs.is_geographic) or
            b != 0 or d != 0 or a <= 0 or e >= 0):
        raise ToolError('浏览器栅格需已识别EPSG的标准北向网格；请选择GIS服务')
    return {'width': width, 'height': height, 'crs': 'EPSG:' + str(epsg), 'epsg': epsg,
            'projected': crs.is_projected, 'transform': descriptor.transform}


def semantics(data, descriptor, tool_id):
    if tool_id == 'insar.normalize':
        return insar_details(data)
    a, b = descriptor.bands[data.band_a - 1], descriptor.bands[data.band_b - 1]
    roles = ROLES[data.index]
    return {'index': data.index, 'formula': '(A-B)/(A+B)', 'band_a': data.band_a, 'band_b': data.band_b,
            'band_a_role': roles[0], 'band_b_role': roles[1], 'negative_reflectance': data.negative_reflectance,
            'calibrated_once': True, 'calibration': {'a_scale': a.scale, 'a_offset': a.offset, 'b_scale': b.scale, 'b_offset': b.offset}}


def prepare(repo, project_id, payload, *, lease=None):
    registration, data = registration_for(payload)
    with repo.store._connect() as connection:
        if not lease:
            from .extensions import require_tool
            require_tool(payload.request.tool_id, repo.store, connection=connection, implementation_id=payload.request.implementation_id)
        _, descriptor, blob, _ = bound_source(connection, repo, project_id, payload, data, lease=lease)
    grid = grid_for(descriptor)
    try:
        registration.preflight(data, {'source': SourceState(descriptor)})
        indices = [data.band_a, data.band_b] if payload.request.tool_id == 'raster.index' else [data.band]
        bands = []
        total = 0
        with opened(blob) as ds:
            for index in indices:
                values, valid = band_values(ds, index)
                pixels = np.where(valid, values, 0).astype('<f8').tobytes(order='C')
                mask = valid.astype('uint8').tobytes(order='C')
                total += len(pixels) + len(mask)
                if total > CONTRACT['limits']['input_bytes']:
                    raise ToolError('browser raster input budget exceeded', 413)
                bands.append({'index': index, 'values_base64': base64.b64encode(pixels).decode('ascii'), 'valid_base64': base64.b64encode(mask).decode('ascii')})
        result = {'engine_version': CONTRACT['version'], 'tool_id': payload.request.tool_id, 'tool_version': payload.tool_version,
                  'input': data.model_dump(mode='json'), 'source': payload.sources['source'].model_dump(mode='json'),
                  'grid': grid, 'bands': bands, 'semantics': semantics(data, descriptor, payload.request.tool_id)}
        validate_web_json_numbers(result)
        return result
    except RasterioError:
        raise ToolError('unable to read browser raster source') from None
    except ValueError as error:
        raise ToolError(str(error)) from error


def single_ifd(blob):
    # Only a classic TIFF, one image, no hidden masks/subimages or external links.
    if blob[:4] not in (b'II*\x00', b'MM\x00*'):
        raise ToolError('browser output must be a single classic GeoTIFF')
    endian = '<' if blob[:2] == b'II' else '>'
    try:
        offset = struct.unpack_from(endian + 'I', blob, 4)[0]
        count = struct.unpack_from(endian + 'H', blob, offset)[0]
        end = offset + 2 + count * 12
        if count > 64 or struct.unpack_from(endian + 'I', blob, end)[0] != 0:
            raise ToolError('browser GeoTIFF has extra images')
        tags = [struct.unpack_from(endian + 'H', blob, offset + 2 + i * 12)[0] for i in range(count)]
        if len(set(tags)) != len(tags) or any(tag in tags for tag in (330, 338)):
            raise ToolError('browser GeoTIFF has duplicate tags or subimages')
    except struct.error:
        raise ToolError('invalid browser TIFF directory') from None


def publish(repo, project_id, payload, *, lease=None):
    registration, data = registration_for(payload)
    fingerprint = version(payload.model_dump(mode='json'))
    try:
        blob = base64.b64decode(payload.tiff_base64, validate=True)
    except ValueError:
        raise ToolError('invalid browser TIFF encoding') from None
    if not blob or len(blob) > CONTRACT['limits']['output_bytes']:
        raise ToolError('browser TIFF output exceeds 2 MiB', 413)
    with repo.store._connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        project = repo._project(connection, project_id)
        from .browser_tasks import guard_publication
        if lease:
            committed=guard_publication(connection,repo,project_id,payload,lease,fingerprint)
            if committed:return committed
        previous = connection.execute('SELECT request_hash,record FROM gis_tasks WHERE project_id=? AND request_key=?', (project_id, payload.request.request_key)).fetchone()
        if previous and not lease:
            if previous[0] != fingerprint:
                raise ToolError('request_key already belongs to different input', 409)
            return TaskRecord.model_validate_json(previous[1])
        if not lease:
            from .extensions import require_tool
            require_tool(payload.request.tool_id, repo.store, connection=connection, implementation_id=payload.request.implementation_id)
        project, source, _, origin = bound_source(connection, repo, project_id, payload, data, lease=lease)
        leased_task=repo._task(connection,project_id,lease[0]) if lease else None
        if (leased_task is None or leased_task.publish_layer) and len(project.layers) >= 100:
            raise ToolError('project supports at most 100 layers', 413)
        grid = grid_for(source)
        try:
            registration.preflight(data, {'source': SourceState(source)})
            single_ifd(blob)
            checked_tiff_blocks(blob)
            with opened(blob) as ds:
                if (ds.width != grid['width'] or ds.height != grid['height'] or ds.count != 1 or ds.dtypes != ('float32',) or
                        CRS.from_user_input(ds.crs) != CRS.from_epsg(grid['epsg']) or list(tuple(ds.transform)[:6]) != grid['transform'] or
                        ds.nodata is None or not math.isnan(ds.nodata) or ds.scales != (1.0,) or ds.offsets != (0.0,)):
                    raise ToolError('browser TIFF grid, calibration or NoData differs from contract')
                if payload.request.tool_id == 'insar.normalize' and ds.units[0] != insar_details(data)['output_unit']:
                    raise ToolError('browser TIFF unit differs from explicit InSAR contract')
                values = ds.read(1, masked=True)
                valid_values = values.compressed()
                if not np.isfinite(valid_values).all() or payload.request.tool_id == 'raster.index' and (np.any(valid_values < -1) or np.any(valid_values > 1)):
                    raise ToolError('browser TIFF values violate output range')
            metadata = deepcopy(payload.metadata)
            expected = semantics(data, source, payload.request.tool_id)
            for key, value in expected.items():
                if key == 'calibration':
                    # JSON.stringify serializes 1.0 as 1. Compare the four numbers
                    # exactly, without accepting bools or changing request hashes.
                    claimed = metadata.get(key)
                    if (not isinstance(claimed, dict) or claimed.keys() != value.keys() or
                            any(not finite_web_number(claimed[k]) or claimed[k] != v for k, v in value.items())):
                        raise ToolError('校准参数（calibration）与源波段不一致，请重新选择输入波段并计算后再保存。')
                elif canonical(metadata.get(key)) != canonical(value):
                    raise ToolError('browser raster metadata contradicts the tool request: ' + key)
            if payload.request.tool_id == 'raster.index':
                warnings = metadata.get('warnings', [])
                if not isinstance(warnings, list) or len(warnings) > 4 or any(not isinstance(w, str) or len(w) > 200 for w in warnings):
                    raise ToolError('invalid index warnings')
                # Bind semantic diagnostics to the actual source even for older clients.
                for key in BAND_DIAGNOSTIC_KEYS:
                    metadata.pop(key, None)
                diagnostics = index_band_diagnostics(data, source)
                metadata.update(diagnostics)
                warning = diagnostics.get('band_role_warning')
                if warning and warning not in warnings:
                    warnings.append(warning)
                if len(warnings) > 4:
                    raise ToolError('invalid index warnings')
                metadata['warnings'] = warnings
            descriptor = describe(blob, payload.request.output_name or registration.spec.name, data.index.lower() if payload.request.tool_id == 'raster.index' else 'insar',
                                  {'parents': [origin], 'operation': metadata})
            if payload.request.tool_id == 'raster.index':
                if type(metadata.get('valid_count')) is not int or type(metadata.get('excluded_count')) is not int or metadata['valid_count'] != descriptor.bands[0].valid_count or metadata.get('excluded_count') != source.width * source.height - metadata['valid_count']:
                    raise ToolError('browser raster pixel counts contradict output masks')
                for key in ('negative_pixel_count', 'clipped_count'):
                    if type(metadata.get(key)) is not int or not 0 <= metadata[key] <= source.width * source.height:
                        raise ToolError('invalid browser raster count: ' + key)
                for key in ('minimum', 'maximum', 'mean'):
                    actual, claimed = getattr(descriptor.bands[0], key), metadata.get(key)
                    if (actual is None and claimed is not None or actual is not None and
                            (not finite_web_number(claimed) or not math.isclose(actual, claimed, rel_tol=1e-7, abs_tol=1e-7))):
                        raise ToolError('browser raster statistics contradict output pixels: ' + key)
            artifact = {'type': 'RasterResult', 'raster': descriptor.model_dump(mode='json'), 'metadata': metadata,
                        'preview': {'url': '/v1/rasters/' + descriptor.id + '/preview.png?band=1', 'bounds': list(descriptor.bounds)},
                        'download_url': '/v1/rasters/' + descriptor.id + '/download.tif'}
            if payload.request.tool_id == 'raster.index':
                artifact['warnings'] = metadata['warnings']
            return save_browser_output(connection, repo, project, payload, registration, CONTRACT, fingerprint, artifact, [origin], raster=(descriptor, blob), lease=lease)
        except RasterioError:
            raise ToolError('invalid browser GeoTIFF output') from None
        except ValueError as error:
            raise ToolError(str(error)) from error


async def read_payload(request, model, limit):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise HTTPException(413, 'browser raster request exceeds budget')
        body.extend(chunk)
    try:
        return model.model_validate(json.loads(body))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise HTTPException(422, 'invalid browser raster request') from None


@router.post('/{project_id}/browser-raster-input')
async def raster_input(project_id: str, request: Request, repo: Repo):
    payload = await read_payload(request, RasterPreparation, 8192)
    return await run_in_threadpool(call, prepare, repo, project_id, payload)


@router.post('/{project_id}/browser-raster-results', status_code=201)
async def raster_output(project_id: str, request: Request, repo: Repo):
    payload = await read_payload(request, RasterPublication, CONTRACT['limits']['publication_bytes'])
    try:
        return await run_in_threadpool(call, publish, repo, project_id, payload)
    except sqlite3.Error:
        raise HTTPException(503, 'GIS resource storage unavailable') from None
