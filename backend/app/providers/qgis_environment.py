"""Local QGIS discovery and a per-GIS-data-directory executable preference."""
import json
import os
from pathlib import Path
import shutil
import sys


def settings_path(store=None):
    if store is None:
        from ..store import get_store
        store = get_store()
    return store.path.parent / 'qgis-executable.json'


def configured_path(store=None):
    try:
        saved = json.loads(settings_path(store).read_text())
        if saved.get('path'):
            return saved['path'], 'saved'
    except (OSError, ValueError, TypeError):
        pass
    value = os.environ.get('GEOSPACE_QGIS_EXECUTABLE')
    return (value, 'environment') if value else (None, 'auto')


def discover_paths():
    candidates = []
    for name in ('qgis_process', 'qgis_process-qgis.bat', 'qgis_process.bat'):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    roots = []
    if os.name == 'nt':
        roots = [Path(os.environ.get('ProgramFiles', 'C:/Program Files')), Path('C:/'), Path('E:/')]
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\QGIS') as key:
                roots.append(Path(winreg.QueryValueEx(key, 'InstallPath')[0]).parent)
        except OSError:
            pass
    elif sys.platform == 'darwin':
        roots = [Path('/Applications'), Path.home()/'Applications']
    else:
        roots = [Path('/usr'), Path('/usr/local'), Path('/opt')]
        if Path('/proc/sys/fs/binfmt_misc/WSLInterop').exists():
            roots += [Path('/mnt/c/Program Files'), Path('/mnt/c'), Path('/mnt/e'), Path('/mnt/e/Program Files')]
    for root in roots:
        for pattern in ('QGIS*/bin/qgis_process*', 'OSGeo4W*/bin/qgis_process*',
                        'QGIS*.app/Contents/MacOS/qgis_process', 'QGIS*.app/Contents/MacOS/bin/qgis_process', 'bin/qgis_process'):
            try:
                candidates.extend(root.glob(pattern))
            except OSError:
                pass
    result = []
    for candidate in candidates:
        if candidate.name not in {'qgis_process','qgis_process.exe','qgis_process.bat','qgis_process-qgis.bat','qgis_process-qgis-ltr.bat'}:
            continue
        if candidate.is_file() and str(candidate) not in result:
            result.append(str(candidate))
    return result[:32]


def selected_path(store=None):
    configured, _ = configured_path(store)
    if configured:
        return Path(configured) if Path(configured).is_file() else None
    return next((Path(path) for path in discover_paths()), None)


def status(store=None):
    from . import qgis
    configured, source = configured_path(store)
    selected = selected_path(store)
    result = {'configured_path':configured or '', 'source':source, 'path':str(selected) if selected else None,
              'candidates':discover_paths(), 'available':False, 'version':None, 'algorithm_count':0}
    if not selected:
        return {**result,'message':'未找到 QGIS。请安装 QGIS，或选择本机 qgis_process / 官方启动脚本。'}
    try:
        raw = qgis.invoke('list', timeout=15, _path=selected)
        count = sum(len(value.get('algorithms', {})) for value in raw.get('providers', {}).values())
        return {**result,'available':True,'version':raw.get('qgis_version'),'algorithm_count':count,'message':'QGIS Processing 已连接。'}
    except Exception as error:
        return {**result,'message':str(error)}


def select(store, path):
    from . import qgis
    from ..registry import ToolError
    if path is not None:
        candidate = Path(path).expanduser()
        if not candidate.is_absolute() or not candidate.is_file() or candidate.name not in {
                'qgis_process','qgis_process.exe','qgis_process.bat','qgis_process-qgis.bat','qgis_process-qgis-ltr.bat'}:
            raise ToolError('请选择 qgis_process 可执行文件或 QGIS 官方启动脚本的绝对路径', 422)
        # Verify before replacing a working selection.
        raw = qgis.invoke('list', timeout=15, _path=candidate)
        if not isinstance(raw.get('providers'), dict) or not raw.get('qgis_version'):
            raise ToolError('所选程序未返回有效 QGIS Processing 目录', 422)
        path = str(candidate)
    destination = settings_path(store)
    temporary = destination.with_suffix('.tmp')
    temporary.write_text(json.dumps({'path':path})+'\n')
    temporary.replace(destination)
    with qgis._lock:
        qgis._cache.clear()
    return status(store)
