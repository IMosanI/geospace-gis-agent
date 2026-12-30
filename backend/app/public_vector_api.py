"""Project-scoped, short-lived OpenStreetMap previews and atomic layer imports."""
from collections import Counter, OrderedDict
import json
import math
import secrets
import sqlite3
from threading import Lock
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field
from shapely.geometry import shape

from .project_sources import body, publish, saved_import
from .public_vectors import Preview, Search, SourceError, VectorInput, run_query
from .schemas import DatasetDescriptor
from .workspace_api import Repo, call
from .workspace_store import canonical, version

router = APIRouter(prefix='/v1/projects/{project_id}/vectors', tags=['Public vectors'])
TTL = 900
MAX_CACHE = 48 * 1024 * 1024
_cache = OrderedDict()
_lock = Lock()


class Import(VectorInput):
    preview_id: str = Field(pattern='^[a-f0-9]{64}$')
    name: str | None = Field(default=None, min_length=1, max_length=100)

    @property
    def request_key(self):
        return 'osm-' + self.preview_id


def snapshot(key, payload=None):
    # Serialized copies keep the memory budget measurable and concurrent imports independent.
    with _lock:
        now = time.monotonic()
        for expired in [k for k, (until, _) in _cache.items() if until <= now]:
            del _cache[expired]
        if payload is not None:
            if len(payload) > MAX_CACHE:
                raise SourceError('数据超出预览容量，请缩小范围。', 413)
            _cache.pop(key, None)
            _cache[key] = (now + TTL, payload)
            while sum(len(item[1]) for item in _cache.values()) > MAX_CACHE or len(_cache) > 64:
                _cache.popitem(last=False)
        if key not in _cache:
            raise SourceError('预览已过期或不属于该工程，请重新预览。', 410)
        return _cache[key][1]


def sketch(collection, bbox):
    """A bounded, non-georeferenced thumbnail. Never send this to a model as analysis input."""
    w, s, e, n = bbox
    aspect = max(0.01, math.cos(math.radians((n + s) / 2)))
    scale = min(300 / max(1e-9, (e - w) * aspect), 168 / max(1e-9, n - s))

    def xy(x, y):
        return f'{160 + (x - (w + e) / 2) * aspect * scale:.1f},{94 - (y - (s + n) / 2) * scale:.1f}'

    def draw(geom):
        if geom.geom_type == 'Point':
            return 'M' + xy(geom.x, geom.y) + 'h.1'
        if geom.geom_type == 'Polygon':
            return ''.join(draw(r) + 'Z' for r in [geom.exterior, *geom.interiors])
        if hasattr(geom, 'geoms'):
            return ''.join(draw(part) for part in geom.geoms)
        return 'M' + ' '.join(xy(*p) for p in geom.coords)

    rows = collection['features']
    path = ''
    sampled = rows[::math.ceil(len(rows) / 600)]
    for f in sampled:
        part = draw(shape(f['geometry']).simplify(.55 / scale))
        if len(path) + len(part) > 80000:
            return {'path': path, 'sampled': True}
        path += part
    return {'path': path, 'sampled': len(sampled) < len(rows)}


def execute(repo, pid, args):
    try:
        if isinstance(args, Search):
            return {'project_id': pid, **run_query(args)}
        if isinstance(args, Import):
            # The preview ID is also the retry key. Never refetch on import.
            fingerprint = version([args.preview_id, args.name])
            previous = call(saved_import, repo, pid, args.request_key, fingerprint)
            if previous is not None:
                return previous
            raw = snapshot((repo.store.path, pid, args.preview_id))
            desc, collection = json.loads(raw)
            descriptor = DatasetDescriptor.model_validate(desc)
            args.name = args.name or descriptor.name
            descriptor.name = args.name
            return call(publish, repo, pid, 'openstreetmap', args, fingerprint, descriptor, collection)
        desc, collection = run_query(args)
        preview_id = secrets.token_hex(32)
        summary = {'project_id': pid, 'preview_id': preview_id, 'expires_in_seconds': TTL,
                   'name': desc.name, 'feature_count': desc.feature_count, 'geometry_types': desc.geometry_types,
                   'bbox': desc.bbox, 'fields': [f.name for f in desc.fields], 'provenance': desc.provenance,
                   'admin_levels': dict(Counter(f['properties']['admin_level'] for f in collection['features']
                                                if 'admin_level' in f['properties'])),
                   'sample_names': list(dict.fromkeys(f['properties']['name'] for f in collection['features']
                                                     if 'name' in f['properties']))[:5],
                   'sketch': sketch(collection, desc.bbox)}
        snapshot((repo.store.path, pid, preview_id), canonical([desc.model_dump(mode='json'), collection]).encode())
        return summary
    except SourceError as error:
        raise HTTPException(error.status_code, str(error)) from None
    except sqlite3.Error:
        raise HTTPException(503, '无法写入工程，请稍后重试。') from None


@router.post('/{action}')
async def public_vector(project_id: str, action: str, request: Request, repo: Repo):
    model = {'search': Search, 'preview': Preview, 'import': Import}.get(action)
    if not model:
        raise HTTPException(404, '未知公开矢量操作。')
    call(repo.get_project, project_id)
    try:
        args = await body(request, model)
    except HTTPException as error:
        if isinstance(error.detail, list) and error.detail:
            raise HTTPException(422, error.detail[0]['msg'].removeprefix('Value error, ')) from None
        raise
    return await run_in_threadpool(execute, repo, project_id, args)
