"""Synchronous preflight validation, layer shorthand resolution, and self-repair hints."""
from copy import deepcopy
import difflib
from typing import Any
from pydantic import ValidationError

from .catalog_search import ToolSearchInput, search_tools
from .data import describe_collection
from .extensions import require_tool
from .implementations import choose
from .reference_paths import entries
from .raster_core import RasterAnalysisBudgetError
from .raster_grid import CategoricalResamplingError
from .registry import SourceState, ToolError, get_registration, iter_references, list_tools
from .schemas import DataRef
from .workspace_models import ResourceRef

_SHORTHAND_ALLOWED_KEYS = frozenset({'layer', 'layer_id', 'alias', 'band', 'label', 'weight', 'name'})


def resolve_layer_selector(project, selector):
    layers = getattr(project, 'layers', None) or []
    if not layers:
        raise ToolError('project has no layers', 422)
    layer_id = selector if isinstance(selector, str) else selector.get('layer_id') if isinstance(selector, dict) else None
    layer_name = selector if isinstance(selector, str) else selector.get('layer') if isinstance(selector, dict) else None
    if isinstance(layer_id, str) and layer_id.strip():
        lid = layer_id.strip()
        match = next((item for item in layers if item.id == lid), None)
        if match is not None:
            return match
        if isinstance(selector, dict) and selector.get('layer_id'):
            raise ToolError(f'layer_id "{lid}" not found in project', 404)
    query = layer_name.strip() if isinstance(layer_name, str) else ''
    if not query:
        raise ToolError('either layer_id or layer name is required', 422)
    exact = [item for item in layers if item.name.strip() == query]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        ids = ', '.join(item.id for item in exact[:10])
        raise ToolError(f'multiple layers named "{query}" ({ids}); specify layer_id', 422)
    folded = query.lower()
    ci = [item for item in layers if item.name.strip().lower() == folded]
    if len(ci) == 1:
        return ci[0]
    if len(ci) > 1:
        ids = ', '.join(item.id for item in ci[:10])
        raise ToolError(f'multiple layers match "{query}" ({ids}); specify layer_id', 422)
    available = ', '.join(item.name for item in layers[:15])
    raise ToolError(f'layer "{query}" not found in project (available: {available})', 404)


def resolve_layer_shorthands(raw_input: dict[str, Any], project) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    bindings: list[dict[str, Any]] = []

    def walk(node, depth=0, path=''):
        if isinstance(node, list):
            return [walk(item, depth + 1, f'{path}[{idx}]') for idx, item in enumerate(node)]
        if not isinstance(node, dict):
            return node
        if (
            depth >= 1
            and ('layer' in node or 'layer_id' in node)
            and 'kind' not in node
            and 'id' not in node
            and 'step' not in node
            and set(node.keys()) <= _SHORTHAND_ALLOWED_KEYS
        ):
            layer = resolve_layer_selector(project, {'layer': node.get('layer'), 'layer_id': node.get('layer_id')})
            if layer.resource.kind == 'wms':
                raise ToolError(f'layer "{layer.name}" is display-only WMS and cannot be used as analysis input', 422)
            out = {k: v for k, v in node.items() if k not in ('layer', 'layer_id', 'version')}
            out['kind'] = layer.resource.kind
            out['id'] = layer.resource.id
            out['version'] = layer.resource.version
            bindings.append({
                'path': path,
                'layer_id': layer.id,
                'layer_name': layer.name,
                'resource': layer.resource.model_dump(mode='json'),
            })
            return out
        return {k: walk(v, depth + 1, f'{path}.{k}' if path else k) for k, v in node.items()}

    return walk(deepcopy(raw_input), 0, ''), bindings


_PARAM_ALIASES = {
    'min_value': ('minimum', 'value_min', 'vmin'),
    'min': ('minimum', 'value_min', 'vmin'),
    'min_val': ('minimum', 'value_min', 'vmin'),
    'threshold': ('minimum', 'value_min', 'absolute_threshold_mm'),
    'max_value': ('maximum', 'value_max', 'vmax'),
    'max': ('maximum', 'value_max', 'vmax'),
    'max_val': ('maximum', 'value_max', 'vmax'),
    'extent': ('bbox',),
    'bbox': ('extent',),
    'colormap': ('cmap',),
    'palette': ('cmap',),
    'color_map': ('cmap',),
    'group_field': ('field', 'zone_field'),
    'zone_field': ('field', 'group_field'),
    'field_name': ('field', 'group_field', 'zone_field'),
    'right': ('overlay', 'mask'),
    'mask': ('overlay', 'right'),
    'overlay': ('right', 'mask'),
    'units': ('unit', 'area_unit', 'elevation_unit'),
    'unit': ('units', 'area_unit', 'elevation_unit'),
    'band_1': ('band_a', 'before_band', 'red_band'),
    'band_2': ('band_b', 'after_band', 'nir_band'),
    'resolution': ('scale_m', 'pixel_size'),
    'crs': ('target_crs', 'calculation_crs'),
}


def _validation_issue(err: dict[str, Any], registration=None) -> dict[str, Any]:
    loc_parts = tuple(err.get('loc', ()))
    loc = '.'.join(str(p) for p in loc_parts)
    err_type = err.get('type', 'validation_error')
    msg = err.get('msg', 'invalid input')
    field = loc_parts[-1] if loc_parts else None
    if field == 'distance' and registration and registration.spec.id == 'vector.buffer':
        msg = '缓冲距离（distance）必须大于 0，且不超过 100 千米（100000 米）。'
    elif field == 'classes' and registration:
        limits = registration.spec.input_schema.get('properties', {}).get('classes', {})
        if 'minimum' in limits and 'maximum' in limits:
            msg = f"类别数（classes）必须是 {limits['minimum']} 至 {limits['maximum']} 之间的整数。"
    elif 'buffer distance must be at most' in msg:
        loc = 'distance'
        msg = '缓冲距离（distance）不能超过 100 千米（100000 米）。'
    elif err_type == 'missing':
        msg = f'缺少必填参数 {loc}。'
    elif err_type == 'extra_forbidden':
        msg = f'不支持参数 {loc}。'
    elif loc:
        msg = f'参数 {loc} 无效，{msg}'
    issue: dict[str, Any] = {'code': 'validation_error', 'field': loc or None, 'message': msg, 'type': err_type}
    if err_type == 'extra_forbidden' and loc.endswith('version'):
        issue['hint'] = 'DataRef/RasterRef accepts {kind, id, version} or use {layer: "<name>"}.'
    elif err_type == 'extra_forbidden':
        props = list(((registration.spec.input_schema or {}).get('properties') or {}).keys()) if registration else []
        bad_key = str(loc_parts[-1]) if loc_parts else ''
        candidates = [c for c in _PARAM_ALIASES.get(bad_key.lower(), ()) if c in props]
        for close in difflib.get_close_matches(bad_key, props, n=3, cutoff=0.55):
            if close not in candidates:
                candidates.append(close)
        if candidates:
            issue['did_you_mean'] = candidates[0]
            if len(candidates) > 1:
                issue['candidates'] = candidates
            issue['hint'] = f'Did you mean "{candidates[0]}"? Valid fields: {", ".join(props[:15])}'
        else:
            issue['hint'] = 'Check exact allowed parameter names via POST /v1/tools/search with include_compact_schema=true.'
    return issue


def validation_issues(error, registration):
    issues = [_validation_issue(err, registration) for err in
              error.errors(include_context=False, include_input=False, include_url=False)]
    return sorted(issues, key=lambda item: 'did_you_mean' not in item)


def _source_state_for_ref(repo, ref, expected_kind):
    if expected_kind == 'raster':
        from .registry import resolve_raster
        descriptor, _blob, _prov = resolve_raster(repo.store, ref)
        return SourceState(descriptor, None), descriptor
    if expected_kind == 'resource':
        if ref.kind == 'gee-scene':
            from .earthengine.storage import get as get_gee_scene
            descriptor = get_gee_scene(repo.store, ref)
            return SourceState(descriptor, None), descriptor
        info = repo.resource_info(ref, metadata_only=True)
        return SourceState(info['descriptor'], None), info['descriptor']
    if expected_kind == 'connection':
        from .database.storage import get
        record = get(repo.store, ref.id)
        return SourceState(record, None), record
    # Geometry / dataset / vector artifact
    if ref.kind == 'dataset':
        loaded = repo.store.get_dataset(ref.id)
        if loaded is None:
            raise ToolError('dataset not found', 404)
        descriptor, collection = loaded
        return SourceState(descriptor, collection), descriptor
    if ref.kind == 'artifact':
        loaded = repo.store.get_artifact(ref.id)
        if loaded is None:
            raise ToolError('artifact not found', 404)
        body = loaded[0]
        if body.get('type') not in ('Feature', 'FeatureCollection'):
            raise ToolError('artifact must be geometry Feature or FeatureCollection', 422)
        collection = body if body.get('type') == 'FeatureCollection' else {'type': 'FeatureCollection', 'features': [body]}
        descriptor = describe_collection('Artifact ' + ref.id, collection)
        return SourceState(descriptor, collection), descriptor
    raise ToolError(f'unsupported geometry reference kind "{ref.kind}"', 422)


def _enrich_preflight_error(error: ValueError, loaded_descriptors: list[Any]) -> dict[str, Any]:
    message = str(error)
    if isinstance(error, CategoricalResamplingError):
        return {'code': 'categorical_resampling', 'field': 'resampling', 'message': message,
                'hint': '将重采样方法改为 nearest。'}
    if isinstance(error, RasterAnalysisBudgetError):
        return {'code': 'raster_capacity_exceeded', 'message': message,
                'raster': error.raster, 'limits': error.limits, 'exceeded': error.exceeded,
                'hint': 'Crop to a smaller study area or split the raster into tiles, then rerun analysis.'}
    issue: dict[str, Any] = {'code': 'preflight_failed', 'message': message}
    low = message.lower()
    fields: list[str] = []
    bands: list[dict[str, Any]] = []
    for desc in loaded_descriptors:
        raw_fields = getattr(desc, 'fields', None)
        if raw_fields is None and isinstance(desc, dict):
            raw_fields = desc.get('fields')
        if raw_fields:
            for f in raw_fields:
                name = f.get('name') if isinstance(f, dict) else getattr(f, 'name', None)
                if name and name not in fields:
                    fields.append(name)
        raw_bands = getattr(desc, 'bands', None)
        if raw_bands is None and isinstance(desc, dict):
            raw_bands = desc.get('bands')
        if raw_bands:
            for idx, b in enumerate(raw_bands):
                b_idx = b.get('index', idx + 1) if isinstance(b, dict) else getattr(b, 'index', idx + 1)
                b_name = b.get('name', f'Band {b_idx}') if isinstance(b, dict) else getattr(b, 'name', f'Band {b_idx}')
                bands.append({'index': b_idx, 'name': b_name})

    if any(tok in low for tok in ('colormap', 'cmap', 'palette')):
        issue['code'] = 'unknown_colormap'
        sample = ['viridis', 'plasma', 'Blues', 'YlOrRd', 'RdYlBu', 'RdBu', 'terrain', 'coolwarm', 'tab10', 'Set2']
        issue['candidates'] = sample
        issue['hint'] = f'Use a valid matplotlib colormap name (e.g. {", ".join(sample[:6])}).'
    elif fields and any(tok in low for tok in ('field', '字段', 'column', 'property')):
        issue['code'] = 'unknown_field'
        issue['candidates'] = fields[:40]
        issue['hint'] = f'Use one of the available fields: {", ".join(fields[:12])}'
    elif bands and any(tok in low for tok in ('band', '波段', 'index')):
        issue['code'] = 'band_out_of_range'
        issue['available_bands'] = bands[:16]
        issue['hint'] = f'Select a band index within 1..{len(bands)}.'
    elif any(tok in low for tok in ('grid', 'align', 'shape', 'transform', 'crs', 'resolution', '网格', '对齐', '分辨率')):
        issue['code'] = 'grid_mismatch'
        issue['suggested_tool'] = 'raster.align'
        issue['hint'] = 'Resample/align rasters onto a common grid first using raster.align.'
    return issue


def preflight_task(
    repo,
    project_id: str,
    *,
    tool_id: str,
    raw_input: dict[str, Any],
    implementation_id: str | None = None,
    use_cache: bool = False,
) -> dict[str, Any]:
    project = repo.get_project(project_id)
    registration = get_registration(tool_id)
    if registration is None:
        suggestions = search_tools(list_tools(repo.store), ToolSearchInput(query=tool_id, limit=5))['tools']
        return {
            'valid': False,
            'tool_id': tool_id,
            'cache_hit': False,
            'issues': [{
                'code': 'unknown_tool',
                'message': f'Unknown tool_id "{tool_id}"',
                'candidates': [s['id'] for s in suggestions],
            }],
        }

    try:
        resolved_input, bindings = resolve_layer_shorthands(raw_input, project)
    except ToolError as error:
        return {
            'valid': False,
            'tool_id': tool_id,
            'cache_hit': False,
            'issues': [{'code': 'layer_resolution_error', 'message': str(error)}],
        }

    try:
        require_tool(tool_id, repo.store, implementation_id=implementation_id)
    except ToolError as error:
        return {
            'valid': False,
            'tool_id': tool_id,
            'cache_hit': False,
            'resolved_input': resolved_input,
            'issues': [{'code': 'extension_disabled', 'message': str(error)}],
        }

    try:
        data = registration.model.model_validate(resolved_input)
    except ValidationError as error:
        issues = validation_issues(error, registration)
        return {
            'valid': False,
            'tool_id': tool_id,
            'cache_hit': False,
            'resolved_input': resolved_input,
            'issues': issues,
        }

    try:
        _, selected_impl = choose(tool_id, implementation_id, registration.handler, data)
    except ToolError as error:
        return {
            'valid': False,
            'tool_id': tool_id,
            'cache_hit': False,
            'resolved_input': resolved_input,
            'issues': [{'code': 'implementation_unavailable', 'message': str(error)}],
        }

    # Check project membership and build SourceState inputs for tool preflight.
    with repo.store._connect() as c:
        allowed = {(l.resource.kind, l.resource.id) for l in project.layers}
        for (aid,) in c.execute(
            "SELECT DISTINCT json_extract(record, '$.artifact_id') FROM gis_tasks WHERE project_id=? AND status='succeeded' AND json_extract(record, '$.artifact_id') IS NOT NULL",
            (project_id,),
        ).fetchall():
            if aid:
                allowed.add(('artifact', aid))
        allowed.update(('gee-scene', row[0]) for row in c.execute('SELECT id FROM gis_gee_scenes WHERE project_id=?', (project_id,)))
        allowed.update(('connection', row[0]) for row in c.execute('SELECT id FROM gis_connections WHERE project_id=?', (project_id,)))

    sources: dict[str, Any] = {}
    loaded_descriptors: list[Any] = []
    try:
        for slot in registration.reference_slots:
            ref = getattr(data, slot, None)
            if ref is None:
                continue
            if (ref.kind, ref.id) not in allowed:
                raise ToolError(f'input resource in "{slot}" must belong to this project', 422)
            state, desc = _source_state_for_ref(repo, ref, registration.reference_types.get(slot, 'geometry'))
            sources[slot] = state
            if desc is not None:
                loaded_descriptors.append(desc)

        for slot in registration.reference_lists:
            refs = getattr(data, slot, None) or []
            slot_states = []
            for ref in refs:
                if (ref.kind, ref.id) not in allowed:
                    raise ToolError(f'input resource in "{slot}" must belong to this project', 422)
                state, desc = _source_state_for_ref(repo, ref, registration.reference_types.get(slot, 'geometry'))
                slot_states.append(state)
                if desc is not None:
                    loaded_descriptors.append(desc)
            sources[slot] = slot_states

        dataset_id = getattr(data, 'dataset_id', None)
        if dataset_id is not None:
            ref = DataRef(kind='dataset', id=dataset_id)
            if ('dataset', dataset_id) not in allowed:
                raise ToolError('input dataset must belong to this project', 422)
            state, desc = _source_state_for_ref(repo, ref, 'geometry')
            sources.setdefault('source', state)
            if desc is not None:
                loaded_descriptors.append(desc)

        if tool_id=='vector.buffer' and selected_impl=='qgis' and 'source' in sources:
            from .geometry import MAX_BUFFER_FEATURES
            if sources['source'].descriptor.feature_count>MAX_BUFFER_FEATURES:
                raise ValueError(f'QGIS 单批最多 {MAX_BUFFER_FEATURES} 个要素。请先筛选，或在需要融合时选用内置融合缓冲。')
        if registration.preflight is not None:
            registration.preflight(data, sources)
        resolved_input,_,token=repo.freeze_inputs(project,registration,data,selected_impl,resolved_input)
    except (ToolError, ValueError) as error:
        return {
            'valid': False,
            'tool_id': tool_id,
            'implementation_id': selected_impl,
            'cache_hit': False,
            'resolved_input': resolved_input,
            'issues': [_enrich_preflight_error(error, loaded_descriptors)],
        }

    warnings = []
    if tool_id == 'raster.index' and 'source' in sources:
        from .spectral_tools import index_band_warnings
        warnings.extend(index_band_warnings(data, sources['source'].descriptor))

    cache_hit = False
    cached_artifact_id = None
    if use_cache and tool_id != 'python.run' and not (selected_impl and selected_impl.startswith('browser')):
        cache_key = repo.compute_task_cache_key(registration, data, selected_impl, resolved_input)
        with repo.store._connect() as c:
            found = repo._lookup_cached_artifact(c, project_id, cache_key)
        if found is not None:
            cache_hit = True
            cached_artifact_id = found[0]

    return {
        'valid': True,
        'tool_id': tool_id,
        'tool_version': registration.spec.version,
        'implementation_id': selected_impl,
        'resolved_input': resolved_input,
        'resolved_bindings': bindings,
        'preflight_token': token,
        'cache_hit': cache_hit,
        'cached_artifact_id': cached_artifact_id,
        'issues': [],
        **({'warnings': warnings} if warnings else {}),
    }
