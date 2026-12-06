"""Availability and explicit replacement of a layer's resource, without rewriting history."""
from .registry import ToolError


def _legacy_reason(legacy):
    if legacy.origin in ('qgis', 'arcgis'):
        label = 'QGIS' if legacy.origin == 'qgis' else 'ArcGIS Pro'
        suffix = f'（子图层：{legacy.layer}）' if legacy.layer else ''
        return f'{label} 源文件：' + legacy.path + suffix
    return '旧CCB源文件：' + legacy.path


def availability(repo, layer):
    ref = layer.resource
    result = {'layer_id': layer.id, 'resource': ref.model_dump(mode='json'),
              'kind': {'dataset': 'vector', 'raster': 'raster'}.get(ref.kind)}
    try:
        info = repo.resource_info(ref, metadata_only=True)
        result['kind'] = info['kind']
        if info['kind'] == 'wms':
            from .wms import wms_availability
            status = wms_availability(repo, ref.id, layer.project_id)
            result['cache_version'] = status['connection_revision']
            result['managed'] = status['managed']
            if not status['available']:
                return {**result, 'status': status['status'], 'reason': status['reason']}
        # A managed raster's catalog entry survives a missing file. Inspect only
        # its stat here; polling must not load image BLOBs or decode pixels.
        if info['kind'] == 'raster':
            raster_id = info['descriptor']['id']
            with repo.store._connect() as c:
                managed = c.execute('SELECT 1 FROM managed_rasters WHERE id=?', (raster_id,)).fetchone()
                stored = c.execute('SELECT 1 FROM raster_datasets WHERE id=?', (raster_id,)).fetchone()
            if managed:
                from uuid import UUID
                UUID(raster_id)
                root = (repo.store.path.parent / 'rasters').resolve()
                path = root / (raster_id + '.tif')
                if path.resolve().parent != root or not path.is_file():
                    raise ToolError('managed raster file is unavailable', 404)
                if path.stat().st_size != info['descriptor']['byte_size']:
                    raise ToolError('managed raster file size changed', 409)
            elif not stored:
                raise ToolError('raster pixels are unavailable', 404)
        return {**result, 'status': 'ready'}
    except ToolError as error:
        if error.status_code not in (404, 409):
            raise
        return {**result, 'status': 'missing' if error.status_code == 404 else 'version_mismatch',
                'reason': (_legacy_reason(layer.legacy_source) if layer.legacy_source else str(error))}
    except (OSError, ValueError):
        return {**result, 'status': 'missing', 'reason': 'resource file is unavailable'}


def project_availability(repo, project_id):
    project = repo.get_project(project_id)
    return {'project_id': project.id, 'project_revision': project.revision,
            'layers': [availability(repo, layer) for layer in project.layers]}


def require_available(repo, layer):
    status = availability(repo, layer)
    if status['status'] != 'ready':
        raise ToolError('layer source is unavailable; rebind its data before analysis',
                        404 if status['status'] == 'missing' else 409)
    return status


def rebind(repo, project_id, layer_id, request):
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        project = repo._project(c, project_id)
        layer = next((value for value in project.layers if value.id == layer_id), None)
        if layer is None:
            raise ToolError('layer not found in project', 404)
        if project.revision != request.revision or layer.resource != request.expected_resource:
            raise ToolError('project or layer source changed; reload before rebinding', 409)
        if request.resource.kind == 'wms':
            from .wms import get_wms_resource
            get_wms_resource(repo, request.resource.id, project_id)
        new_info = repo.resource_info(request.resource)
        old = availability(repo, layer)
        if old['kind'] is None:
            raise ToolError('original result metadata is missing; import the replacement as a new layer', 422)
        if new_info['kind'] != old['kind']:
            raise ToolError('replacement must have the same vector or raster type', 422)
        repo.validate_layer_style(request.resource, layer.style)
        layer.resource = request.resource
        layer.source_revision += 1
        repo._save_project(c, project)
    return project
