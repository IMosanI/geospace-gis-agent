"""Review registered node implementations and retain small, observed run receipts.

Capability checks do not execute a tool. Native/version probes are opt-in and
only occur on the read-only validation route, never inside a write transaction.
"""
import platform

from ..registry import ToolError
from .models import EngineExecution


def _text(value):
    return value[:160] if isinstance(value, str) and value else None


def review(node, registration, chosen, browser):
    plan = {
        'tool_id': node.tool_id, 'tool_version': registration.spec.version,
        'implementation_id': chosen, 'selection': 'explicit' if node.implementation_id else 'default',
        'location': 'browser' if browser else 'gis-service',
        'availability': 'registered', 'engine_version': None, 'version_source': None,
        'algorithm_id': None,
    }
    if browser:
        plan.update(availability='workbench_required', engine_version=browser['version'],
                    version_source='browser_contract')
    elif chosen == 'python':
        plan.update(engine_version=platform.python_version(), version_source='service_interpreter')
    elif chosen == 'qgis' and node.tool_id == 'qgis.run':
        plan.update(availability='configured', algorithm_id=node.parameters['algorithm_id'])
    elif chosen == 'qgis' and node.tool_id == 'vector.buffer':
        plan.update(availability='configured', algorithm_id='native:buffer')
    elif chosen in ('arcpy', 'earthengine'):
        # Configured interpreter / project is not proof of license or authentication.
        plan.update(availability='configured')
    return plan


def probe_native(plan, probes):
    """Confirm selected installed native backends at most once per validation."""
    engine = plan['implementation_id']
    if engine == 'qgis' and plan['algorithm_id']:
        from ..providers import qgis
        if engine not in probes:
            catalog = qgis.catalog()
            probes[engine] = (_text(catalog.get('version')), {a['id'] for a in catalog['algorithms']})
        version, algorithms = probes[engine]
        if plan['algorithm_id'] not in algorithms:
            raise ToolError('已安装 QGIS 未提供此节点需要的 ' + plan['algorithm_id'])
        plan.update(availability='runtime_checked', engine_version=version,
                    version_source='qgis_catalog' if version else None)
    elif engine == 'arcpy':
        from ..arcpy_engine import bridge
        if engine not in probes:
            probes[engine] = bridge.probe()
        version = _text(probes[engine].get('version'))
        plan.update(availability='runtime_checked', engine_version=version,
                    version_source='arcpy_status' if version else None)


def observe(c, step, task):
    """Record successful publication once. Never infer actual engine from requested one.

    The service run and published artifact are bound by both ids. Read bounded
    scalar fields rather than copying a potentially 16 MiB geometry into the
    model or duplicating the artifact on each polling request.
    """
    if step.execution is not None or task.status != 'succeeded' or not task.run_id or not task.artifact_id:
        return
    row = c.execute("""
      SELECT json_extract(r.record,'$.implementation_id'), json_extract(r.record,'$.tool_version'),
             json_extract(a.body,'$.metadata.engine_version'), json_extract(a.body,'$.metadata.algorithm_id'),
             json_extract(a.body,'$.metadata.arcpy.version'), json_extract(a.body,'$.metadata.version'),
             json_extract(a.body,'$.metadata.execution.engine_version'),
             json_extract(a.body,'$.metadata.empty_input'), json_extract(a.body,'$.metadata.empty_source'),
             json_extract(a.body,'$.metadata.empty_mask')
        FROM runs AS r JOIN artifacts AS a ON a.id = r.artifact_id
       WHERE r.id=? AND a.id=?""", (task.run_id, task.artifact_id)).fetchone()
    if not row or not _text(row[0]) or not _text(row[1]):
        return
    engine, tool_version = row[:2]
    version = source = algorithm = None
    is_browser = engine.startswith('browser-')
    if is_browser:
        version, source = _text(row[6]), 'browser_contract'
    elif engine == 'python':
        version, source = _text(row[2]), 'worker_interpreter'
    elif engine == 'qgis':
        version, source = _text(row[2]), 'qgis_result'
        if version:
            algorithm = _text(row[3])
    elif engine == 'arcpy':
        # Vector/reprojection handlers nest ArcPy detail; raster.stats flattens it.
        version = _text(row[5] if task.request.tool_id == 'raster.stats' else row[4])
        source = 'arcpy_result'
    empty_shortcut = (engine == 'qgis' and row[7] == 1) or (engine == 'arcpy' and (row[8] == 1 or row[9] == 1))
    step.execution = EngineExecution(
        mode='empty_shortcut' if empty_shortcut else 'published',
        implementation_id=engine, tool_version=tool_version,
        location='browser' if is_browser else 'gis-service',
        engine_version=version, version_source=source if version else None,
        algorithm_id=algorithm, run_id=task.run_id, artifact_id=task.artifact_id,
    )
