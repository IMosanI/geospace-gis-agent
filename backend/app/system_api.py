"""Fast local diagnostics. No model, external database, or QGIS process is run."""
from contextlib import closing
import inspect
import os
import platform
import sqlite3
import time
from importlib import metadata
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends
from .store import Store, get_store
from .service_contract import SERVICE_NAME, SERVICE_VERSION, PROTOCOL_VERSION, FEATURES
from .registry import list_tools
from .modules import list_modules
from .extensions import disabled_extensions
from .catalog_search import ToolSearchInput, search_tools
from .providers.qgis import executable
from .task_runtime import TaskRunner

router = APIRouter(prefix='/v1/system')
STARTED = time.monotonic()
try:
    INSTANCE_ID = str(UUID(os.environ.get('GEOSPACE_SERVICE_INSTANCE_ID', '')))
except ValueError:
    INSTANCE_ID = str(uuid4())

PACKAGES = ('fastapi', 'uvicorn', 'shapely', 'pyproj', 'httpx', 'numpy', 'rasterio', 'pyogrio', 'matplotlib', 'mapclassify', 'psycopg', 'sqlglot')


def package_versions():
    result = {}
    for name in PACKAGES:
        try: result[name] = metadata.version(name)
        except metadata.PackageNotFoundError: result[name] = None
    return result


def storage_check(store):
    try:
        with closing(sqlite3.connect(store.path.resolve().as_uri() + '?mode=ro', uri=True, timeout=0.25)) as connection:
            connection.execute('SELECT 1').fetchone()
            journal = connection.execute('PRAGMA journal_mode').fetchone()[0]
        paths = [store.path, store.path.parent]
        rasters = store.path.parent / 'rasters'
        if rasters.exists(): paths.append(rasters)
        writable = all(os.access(path, os.W_OK) for path in paths)
        return {'status':'ok' if writable else 'error', 'readable':True, 'write_access':writable,
            'write_access_is_permission_check':True, 'journal_mode':journal,
            'message':'工程存储可读取，写入权限检查通过。' if writable else '工程存储缺少写入权限，请检查服务运行账号和数据目录。'}
    except (OSError, sqlite3.Error):
        return {'status':'error', 'readable':False, 'write_access':False,
            'message':'工程存储暂不可读取，请检查文件权限、磁盘与数据库锁；详情见本机服务日志。'}


@router.get('/status')
def status(store: Store = Depends(get_store)):
    versions = package_versions()
    storage = storage_check(store)
    missing = [name for name, version in versions.items() if version is None]
    try: qgis_found = executable() is not None
    except OSError: qgis_found = False
    specs = list_tools(store)
    disabled = disabled_extensions(store)
    defaults = inspect.signature(TaskRunner.__init__).parameters
    return {'service': SERVICE_NAME, 'service_version': SERVICE_VERSION, 'protocol_version': PROTOCOL_VERSION,
        'features':list(FEATURES), 'ready':storage['status']=='ok' and not missing,
        'runtime':{'os':platform.system(), 'python':platform.python_version(),
            'mode':'wsl' if 'microsoft' in platform.release().lower() else 'native',
            'pid':os.getpid(), 'instance_id':INSTANCE_ID, 'uptime_seconds':round(time.monotonic()-STARTED,1)},
        'catalog':{'tool_count':len(specs), 'enabled_module_count':sum(value.enabled and value.id not in disabled for value in list_modules()),
            'version':search_tools(specs,ToolSearchInput(limit=1))['catalog_version']},
        'checks':{'storage':storage,
            'python_gis':{'status':'ok' if not missing else 'error', 'versions':versions, 'missing':missing,
                'message':'内置 GIS 依赖已安装。' if not missing else 'GIS 依赖不完整，请按部署说明安装。'},
            'qgis':{'status':'configured' if qgis_found else 'optional_missing', 'execution_verified':False,
                'message':'已找到 QGIS 程序；版本和算法以工具库实际检查为准。' if qgis_found else '未配置 QGIS；可继续使用内置分析工具。'},
            'postgis':{'status':'project_connection_required', 'message':'数据库在工程中连接；本检查不读取凭据或连接外部数据库。'}},
        'execution':{'mode':'single-service', 'remote_workers':False,
            'configured_concurrency':defaults['concurrency'].default, 'task_timeout_seconds':defaults['timeout'].default},
        'security':{'deployment':'personal-loopback', 'direct_api_user_auth':False,
            'message':'当前 GIS API 供本机服务使用；Web/桌面通过经过认证的宿主网关接入。'}}
