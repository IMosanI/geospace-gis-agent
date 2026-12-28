"""Read-only, project-bound native presentation. Nothing here executes a task.

This is a client of GeoSpace's allowlisted standalone proxy. The catalog can
describe results, but cannot supply HTML, host file names or arbitrary URLs.
"""
import base64
import binascii
import math
import struct

from .geospace_desktop.client import DesktopError, identifier, resource_ref


KINDS = {'map': '专题图', 'raster': '栅格', 'vector': '矢量',
         'report': '统计报告', 'document': '文档', 'task': '任务'}
STATES = {'queued': '排队中', 'running': '运行中', 'succeeded': '已完成',
          'failed': '失败', 'cancelled': '已取消', 'cancelling': '取消中'}
MIME = {'png': 'image/png', 'jpg': 'image/jpeg', 'pdf': 'application/pdf', 'svg': 'image/svg+xml'}
PNG = b'\x89PNG\r\n\x1a\n'
MAX_BINARY = 20 * 1024 * 1024
MAX_PREVIEW = 8 * 1024 * 1024


def txt(value, limit=160):
    return (' '.join(value.split())[:limit] if isinstance(value, str) else '')


def optional_id(v):
    try: return identifier(v)
    except DesktopError: return None


def endpoint(pid, tid, action):
    return '/v1/projects/' + identifier(pid) + '/assistant-results/' + identifier(tid) + '/' + action


def normalize_catalog(data, pid):
    identifier(pid)
    if not isinstance(data, dict) or data.get('project_id') != pid or not isinstance(data.get('results'), list):
        raise DesktopError('成果目录不属于当前工程，或服务版本不兼容')
    cards, ids = [], set()
    for raw in data['results'][:40]:
        if not isinstance(raw, dict): continue
        tid, state, kind = optional_id(raw.get('task_id')), raw.get('status'), raw.get('kind')
        if not tid or tid in ids or not isinstance(state,str) or state not in STATES or not isinstance(kind,str) or kind not in KINDS: continue
        ids.add(tid)
        aid = optional_id(raw.get('artifact_id')) if state == 'succeeded' else None
        fmt = raw.get('format') if raw.get('format') in tuple(MIME) else None
        layer = optional_id(raw.get('output_layer_id')) if aid and kind in ('raster','vector') else None
        try: ref = resource_ref(raw.get('resource')) if layer else None
        except DesktopError: ref = None
        if not ref or ref['kind'] != 'artifact' or ref['id'] != aid: layer = ref = None
        preview = (bool(aid) and kind == 'map' and raw.get('preview_path') == endpoint(pid, tid, 'preview.png'))
        download = (bool(aid) and kind == 'map' and fmt and raw.get('download_path') == endpoint(pid, tid, 'asset/'+fmt))
        metrics = []
        for m in (raw.get('metrics') or [])[:12] if isinstance(raw.get('metrics'), list) else []:
            if not isinstance(m, dict): continue
            label, val = txt(m.get('label'), 56), m.get('value')
            if isinstance(val, str): val = txt(val, 140)
            elif type(val) not in (int, float) or (type(val) is float and not math.isfinite(val)): continue
            if label and val != '': metrics.append((label, str(val), txt(m.get('unit'), 24)))
        cards.append(dict(task=tid, status=state, kind=kind, artifact=aid, layer=layer, ref=ref,
                          name=txt(raw.get('name')) or txt(raw.get('tool_id')) or '未命名任务',
                          tool=txt(raw.get('tool_id'), 96), updated=txt(raw.get('updated_at'), 48),
                          metrics=metrics if aid else [], format=fmt if aid else None,
                          preview=bool(preview), download=bool(download)))
    return cards, data.get('truncated') is True


def catalog(client, pid):
    return normalize_catalog(client.api('GET', '/v1/projects/'+identifier(pid)+'/assistant-results'), pid)


def published_cards(client, pid):
    """The older endpoint includes final model outputs, not model child tasks or raw inputs."""
    identifier(pid)
    layers=client.completed_outputs(pid)
    if not isinstance(layers,list): raise DesktopError('空间成果列表格式无效')
    cards=[]
    for raw in layers[:200]:
        if not isinstance(raw,dict) or raw.get('project_id')!=pid:continue
        layer=optional_id(raw.get('id'))
        try:ref=resource_ref(raw.get('resource'))
        except DesktopError:continue
        if not layer or ref['kind']!='artifact':continue
        cards.append(dict(task=None, status='succeeded', kind='spatial', artifact=ref['id'], layer=layer,
                          ref=ref, style=raw.get('style') if isinstance(raw.get('style'),dict) else {},
                          name=txt(raw.get('name')) or '未命名空间成果',
                          tool='', updated=txt(raw.get('created_at'),48), metrics=[], format=None,
                          preview=False, download=False))
    return cards,len(layers)>200


def map_bytes(client, pid, card, preview):
    if card['kind'] != 'map' or not card['preview' if preview else 'download']:
        raise DesktopError('此成果未提供该文件')
    fmt = 'png' if preview else card['format']
    path = endpoint(pid, card['task'], 'preview.png' if preview else 'asset/'+fmt)
    # Preserve media type and encoding: Client.api() intentionally unwraps data.
    body = client.request('/api/geospace/request', {'method':'GET', 'path':path})
    if not isinstance(body, dict) or body.get('status') != 200 or body.get('encoding') != 'base64' or str(body.get('media_type','')).split(';')[0].lower() != MIME[fmt]:
        raise DesktopError('文件不存在或服务返回类型不符；请刷新成果')
    limit = MAX_PREVIEW if preview else MAX_BINARY
    data = body.get('data')
    if not isinstance(data,str) or not data or len(data) > 4*((limit+2)//3):
        raise DesktopError('文件为空或超过插件读取上限；请在工作台查看')
    try: buf = base64.b64decode(data, validate=True)
    except (ValueError,binascii.Error) as exc: raise DesktopError('不能读取该成果文件') from exc
    if len(buf) > limit: raise DesktopError('成果文件超过读取上限')
    if fmt == 'png':
        if len(buf) < 33 or not buf.startswith(PNG + b'\x00\x00\x00\x0dIHDR'):
            raise DesktopError('不是有效的 PNG')
        if preview:
            w,h = struct.unpack('>II',buf[16:24])
            if not (0 < w <= 4096 and 0 < h <= 4096 and w*h <= 8_000_000):
                raise DesktopError('预览图尺寸超限；可另存原图')
    if fmt == 'jpg' and not buf.startswith(b'\xff\xd8\xff'): raise DesktopError('不是有效的 JPEG')
    if fmt == 'pdf' and not buf.startswith(b'%PDF-'): raise DesktopError('不是有效的 PDF')
    # SVG/PDF are never rendered or opened by the dock, only saved on explicit request.
    return buf
