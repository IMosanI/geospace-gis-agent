"""Native DSH components control admission, never remove running handlers."""
import json
from pathlib import Path
from .registry import ToolError

DEFINITIONS = json.loads(Path(__file__).with_name('extension_contract.json').read_text(encoding='utf-8'))
BY_ID = {value['id']: value for value in DEFINITIONS}


def base_store(store=None):
    from .store import Store, get_store
    while store is not None and not isinstance(store, Store) and hasattr(store, 'store'):
        store = store.store
    return store if isinstance(store, Store) else get_store()


def _read(connection):
    row = connection.execute('SELECT revision,disabled FROM gis_extension_settings WHERE id=1').fetchone()
    return (row[0], set(json.loads(row[1]))) if row else (0, set())


def disabled_extensions(store=None, connection=None):
    if connection is not None:
        return _read(connection)[1]
    with base_store(store)._connect() as connection:
        return _read(connection)[1]


def require_extension(identifier, store=None, *, connection=None):
    if identifier in disabled_extensions(store, connection):
        name = BY_ID.get(identifier, {}).get('name', identifier)
        raise ToolError(name + '组件已关闭，请在扩展管理中开启。', 409)


def tool_enabled(tool_id, store=None, *, connection=None, implementation_id=None):
    from .registry import get_registration
    registration = get_registration(tool_id)
    if registration is None:
        return False
    disabled = disabled_extensions(store, connection)
    return registration.spec.module_id not in disabled and not (implementation_id == 'qgis' and 'qgis.processing' in disabled) and not (implementation_id == 'arcpy' and 'arcpy.processing' in disabled)


def require_tool(tool_id, store=None, *, connection=None, implementation_id=None):
    from .registry import get_registration
    registration = get_registration(tool_id)
    if registration is None:
        raise ToolError('unknown tool_id', 404)
    require_extension(registration.spec.module_id, store, connection=connection)
    if implementation_id == 'arcpy':require_extension('arcpy.processing',store,connection=connection)
    if implementation_id == 'qgis':
        require_extension('qgis.processing', store, connection=connection)


def snapshot(store=None, *, connection=None):
    from .modules import bootstrap
    manager = bootstrap()
    if connection is None:
        with base_store(store)._connect() as active:
            return snapshot(store, connection=active)
    revision, disabled = _read(connection)
    return {'revision': revision, 'managed_by': 'dsh-native-components', 'extensions': [
        {**value, 'enabled': value['id'] not in disabled and (value['id'] not in manager.definitions or value['id'] in manager.enabled),
         'startup_disabled': value['id'] in manager.definitions and value['id'] not in manager.enabled,
         'tool_ids': manager.definitions[value['id']].manifest.tool_ids if value['id'] in manager.definitions else []}
        for value in DEFINITIONS]}


def synchronize(store, disabled):
    selected = set(disabled)
    if len(selected) != len(disabled) or selected - BY_ID.keys():
        raise ToolError('组件集合必须来自已声明的GIS组件，且不能重复。')
    for value in DEFINITIONS:
        if value['id'] not in selected and selected.intersection(value.get('dependencies', [])):
            raise ToolError('组件依赖未启用：' + value['name'], 409)
    with base_store(store)._connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        revision, previous = _read(connection)
        if selected != previous:
            connection.execute('INSERT INTO gis_extension_settings VALUES (1,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,disabled=excluded.disabled',
                               (revision + 1, json.dumps(sorted(selected))))
        return snapshot(store, connection=connection)


def request_extension(method, path):
    """Only new feature requests; existing maps, cancellation and results survive."""
    import re
    if method == 'POST' and path in ('/v1/project-packages/import', '/v1/project-packages/legacy', '/v1/project-packages/qgis', '/v1/project-packages/arcgis') or method == 'GET' and re.fullmatch(r'/v1/projects/[^/]+/package', path):
        return 'workspace.packages'
    if method=='POST' and path=='/v1/figures':return 'map.cartography'
    if path=='/v1/providers/arcpy/status':return 'arcpy.processing'
    if path=='/v1/earthengine/catalog' or re.fullmatch(r'/v1/projects/[^/]+/gee/(?:search|scenes)',path):return 'earthengine.cloud'
    if method == 'GET' and path == '/v1/model-tools':
        return 'workflow.models'
    if method == 'GET' and path == '/v1/source-adapters':
        return 'data.online'
    if method not in ('POST', 'PATCH'):
        return None
    if re.fullmatch(r'/v1/projects/[^/]+/geoserver/connections(?:/[^/]+/(?:reconnect|workspaces|catalog|publish-shapefile|publish-postgis|remove-layer|map-layers|wms-info))?', path):
        return 'publish.geoserver'
    if re.fullmatch(r'/v1/projects/[^/]+/wms/connections(?:/[^/]+/(?:reconnect|layers))?', path):
        return 'map.wms'
    if re.fullmatch(r'/v1/projects/[^/]+/stac/(?:search|[^/]+/import)', path):
        return 'data.stac'
    if re.fullmatch(r'/v1/projects/[^/]+/vectors/(?:search|preview|import)', path):
        return 'data.online'
    if re.fullmatch(r'/v1/(?:projects/[^/]+/)?sources(?:/[^/]+/import)?', path):
        return 'data.online'
    if re.fullmatch(r'/v1/projects/[^/]+/connections(?:/[^/]+/(?:reconnect|table-info))?', path):
        return 'data.postgis'
    if re.fullmatch(r'/v1/projects/[^/]+/drawings', path):
        return 'workspace.drawing'
    if path == '/v1/workflows' or re.fullmatch(r'/v1/projects/[^/]+/models(?:/[^/]+)?', path) or re.fullmatch(r'/v1/projects/[^/]+/model-runs', path):
        return 'workflow.models'
    return None
