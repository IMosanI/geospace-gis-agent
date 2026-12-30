"""Bounded OpenStreetMap queries. The client never supplies a URL or Overpass expression."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import re
import threading
from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
import shapely
from shapely.errors import GEOSException
from shapely.geometry import LineString, Point, Polygon, box, mapping
from shapely.ops import polygonize_full

from .data import MAX_FEATURES, describe_collection
from .json_values import finite_web_number
from .sources import Budget, SafeHTTP, SourceError, _open, allowed_hosts

HOST = 'overpass-api.de'
ENDPOINT = f'https://{HOST}/api/interpreter'
CREDIT = '© OpenStreetMap contributors · ODbL'
COPYRIGHT = 'https://www.openstreetmap.org/copyright'
LIMIT = min(5000, MAX_FEATURES)
CATEGORIES = {'boundary': '行政区边界', 'districts': '下级行政区', 'roads': '道路',
              'waterways': '河流水系', 'water': '水域面', 'buildings': '建筑轮廓', 'poi': '兴趣点'}
NOTES = {
    'boundary': '来自社区标绘，仅供分析参考，不能代替法定行政区划或标准地图。',
    'districts': '仅含 OSM 关联的下级区域，需核对层级、数量和覆盖范围。',
    'roads': '使用 highway 线要素，含步道等非机动车道路。',
    'waterways': '提取标注为 waterway 的水道线，水面请选水域面。',
    'water': '提取 natural=water 或 waterway=riverbank 的闭合面与多面关系。',
    'buildings': '提取标有 building 的建筑轮廓，不推断建筑高度。',
    'poi': '节点使用原位置，线和面使用外接矩形中心近似定位，属性 location 标明类型。',
}
POI = {
    'all': ['amenity', 'shop', 'tourism', 'leisure', 'public_transport'],
    'hospital': ['amenity=hospital'], 'school': ['amenity=school'], 'university': ['amenity=university'],
    'food': ['amenity=restaurant|cafe|fast_food|food_court'], 'shop': ['shop'],
    'tourism': ['tourism'], 'transport': ['public_transport', 'highway=bus_stop', 'railway=station'],
    'park': ['leisure=park'], 'pharmacy': ['amenity=pharmacy'], 'bank': ['amenity=bank'],
}
_gate = threading.BoundedSemaphore(2)


def transport():
    if 'GEOSPACE_SOURCE_HOSTS' in os.environ and HOST not in allowed_hosts():
        raise SourceError('当前部署的在线数据源白名单未启用 overpass-api.de。', 403)

    @contextmanager
    def opener(url, addresses, timeout):
        with _open(url, addresses, timeout, headers={'User-Agent': 'GeoSpace/1.0 (GIS workstation)',
                                                      'Accept-Encoding': 'gzip'}) as response:
            if response.status == 429:
                raise SourceError('OpenStreetMap 查询频率超限，请稍后重试。', 429)
            if response.status == 504:
                raise SourceError('OpenStreetMap 查询超时，请缩小范围或稍后再试。', 504)
            yield response

    return SafeHTTP(hosts={HOST}, opener=opener, json_timeout=30, json_gzip=True)


class VectorInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, allow_inf_nan=False)


class Search(VectorInput):
    place: str | None = Field(default=None, min_length=1, max_length=80)
    parent_id: int | None = Field(default=None, strict=True, ge=1, le=9999999999)

    @model_validator(mode='after')
    def valid_search(self):
        if bool(self.place) == bool(self.parent_id):
            raise ValueError('请提供一个地名、行政区划代码或上级关系编号。')
        if self.place and not re.fullmatch(r"[\w .·'’-]+", self.place):
            raise ValueError('请使用行政区全名或行政区划代码。')
        return self


class Preview(VectorInput):
    category: str
    relation_id: int | None = Field(default=None, strict=True, ge=1, le=9999999999)
    bbox: list[float] | None = None
    admin_level: int | None = Field(default=None, strict=True, ge=2, le=12)
    poi_type: str | None = None

    @field_validator('bbox', mode='before')
    @classmethod
    def validate_bbox(cls, v):
        if v is None:
            return None
        if not isinstance(v, list) or len(v) != 4 or not all(map(finite_web_number, v)):
            raise ValueError('请输入西、南、东、北四个 WGS84 经纬度。')
        w, s, e, n = v
        if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
            raise ValueError('经纬度越界或范围为空，请检查西南角和东北角。')
        return v

    @model_validator(mode='after')
    def validate_scope(self):
        if self.category not in CATEGORIES:
            raise ValueError('未知公开矢量类型。')
        if bool(self.relation_id) == bool(self.bbox) or (self.category in ('boundary', 'districts') and self.bbox):
            raise ValueError('请明确选择一个行政区或矩形范围，行政区边界必须先查找地名。')
        if self.poi_type is not None and (self.category != 'poi' or self.poi_type not in POI):
            raise ValueError('请选择支持的 POI 类型。')
        if self.admin_level is not None and self.category != 'districts':
            raise ValueError('只有下级行政区支持层级筛选。')
        return self


def fetch(http, budget, expression, limit):
    query = '[out:json][timeout:12][maxsize:67108864];' + expression
    try:
        result = http.get_json(ENDPOINT + '?' + urlencode({'data': query}), budget)
    except SourceError as error:
        if error.status_code in (429, 504):
            raise
        if error.status_code == 413:
            raise SourceError('在线数据量或耗时超限，请缩小范围或细分类型。', 413) from None
        raise SourceError('暂时无法读取 OpenStreetMap，请检查网络或稍后重试。') from error
    if not isinstance(result.get('elements'), list) or result.get('remark'):
        raise SourceError('OpenStreetMap 未返回完整结果，请缩小范围或稍后重试。')
    if len(result['elements']) > limit:
        raise SourceError(f'匹配结果超过 {limit} 条，请缩小范围、指定层级或细分类型。未导入截断数据。', 413)
    return result['elements'], result.get('osm3s', {}).get('timestamp_osm_base')


def admin(rel_id):
    return f'rel({rel_id})["boundary"="administrative"]'


def children(parent_id, level=None):
    clause = f'["admin_level"="{level}"]' if level else ''
    return admin(parent_id) + ';rel(r:"subarea")["boundary"="administrative"]' + clause


def search(http, budget, args):
    if args.parent_id:
        query = children(args.parent_id)
    else:
        key = 'division_code' if args.place.isdecimal() else 'name'
        query = f'rel["boundary"="administrative"]["{key}"="{args.place}"]'
    rows, date = fetch(http, budget, query + ';out tags bb 101;', 100)
    if not rows and args.place and not args.place.isdecimal():
        # OSM frequently stores Chinese city names without 市 as an alternative name.
        fallback = f'rel["boundary"="administrative"]["alt_name"="{args.place}"];out tags bb 101;'
        rows, date = fetch(http, budget, fallback, 100)
    places = []
    for row in rows:
        t, b = row['tags'], row['bounds']
        places.append({'relation_id': row['id'], 'name': t['name'], 'admin_level': t.get('admin_level'),
                       'division_code': t.get('division_code'), 'region': t.get('is_in') or t.get('wikipedia'),
                       'bbox': [b['minlon'], b['minlat'], b['maxlon'], b['maxlat']]})
    return {'places': places, 'osm_timestamp': date, 'attribution': CREDIT, 'license_url': COPYRIGHT}


def coords(row):
    points = [(p['lon'], p['lat']) for p in row['geometry']]
    if not all(finite_web_number(x) and finite_web_number(y) and -180 <= x <= 180 and -90 <= y <= 90
               for x, y in points):
        raise ValueError('invalid coordinates')
    return points


def polygon(row):
    if row['type'] == 'way':
        ring = coords(row)
        if len(ring) < 4 or ring[0] != ring[-1]:
            raise ValueError('unclosed way')
        result = Polygon(ring)
    else:
        lines = [LineString(coords(m)) for m in row['members']
                 if m['type'] == 'way' and m['role'] in ('outer', 'inner', '')]
        if any(m['type'] == 'relation' and m['role'] in ('outer', 'inner') for m in row['members']):
            raise ValueError('missing nested geometry')
        faces, cuts, dangles, invalid = polygonize_full(lines)
        if faces.is_empty or not all(p.is_empty for p in (cuts, dangles, invalid)):
            raise ValueError('incomplete relation')
        # Preserve islands, enclaves and holes even when the constituent ways run backwards.
        result = shapely.build_area(shapely.GeometryCollection(lines))
    if result.is_empty or not result.is_valid:
        raise ValueError('invalid polygon')
    return result


def tag_filter(tag):
    key, _, value = tag.partition('=')
    if not value:
        return f'["{key}"]'
    return f'["{key}"~"^({value})$"]' if '|' in value else f'["{key}"="{value}"]'


def thematic(args, bounds):
    w, s, e, n = bounds
    if e - w > 4 or n - s > 4:
        raise SourceError('范围过大，请选择市县或地图局部范围。', 413)
    bbox = '(' + ','.join(f'{coord:.8f}' for coord in (s, w, n, e)) + ')'
    kind = args.category
    if kind == 'poi':
        clauses = ['nwr' + tag_filter(tag) for tag in POI[args.poi_type or 'all']]
    elif kind == 'roads':
        clauses = ['way["highway"]["area"!="yes"]']
    elif kind == 'waterways':
        clauses = ['way["waterway"~"^(river|stream|canal|ditch|drain|tidal_channel|brook|fairway)$"]']
    else:
        tags = ['["building"]["building"!="no"]'] if kind == 'buildings' else ['["natural"="water"]', '["waterway"="riverbank"]']
        clauses = [prefix + tag for prefix in ('way', 'rel["type"="multipolygon"]') for tag in tags]
    output = 'center' if kind == 'poi' else 'geom'
    return '(' + ''.join(c + bbox + ';' for c in clauses) + f');out {output} {LIMIT + 1};'


def clipped(row, category, mask):
    if category == 'poi':
        point = row if row['type'] == 'node' else row['center']
        geom = Point(point['lon'], point['lat'])
        return geom if mask.covers(geom) else None
    line = category in ('roads', 'waterways')
    geom = LineString(coords(row)) if line else polygon(row)
    if not geom.is_valid:
        raise ValueError('invalid shape')
    if not mask.intersects(geom):
        return None
    if not mask.covers(geom):
        geom = geom.intersection(mask)
    if geom.geom_type == 'GeometryCollection':
        parts = [p for p in geom.geoms if p.geom_type == ('LineString' if line else 'Polygon')]
        geom = shapely.union_all(parts)
    return geom if not geom.is_empty and shapely.get_dimensions(geom) == (1 if line else 2) else None


def feature(row, geom, kind):
    tags = row.get('tags', {})
    keys = ('name', 'name:zh', 'name:en', 'division_code', 'admin_level', 'boundary', 'highway', 'ref',
            'surface', 'lanes', 'oneway', 'bridge', 'tunnel', 'waterway', 'water', 'natural', 'building',
            'building:levels', 'height', 'amenity', 'shop', 'tourism', 'leisure', 'public_transport', 'railway',
            'addr:street', 'addr:housenumber')
    props = {k: tags[k] for k in keys if isinstance(tags.get(k), str)}
    props['osm_id'] = f"{row['type']}/{row['id']}"
    if kind == 'poi':
        props['location'] = 'node' if row['type'] == 'node' else 'bbox_center'
    return {'type': 'Feature', 'id': props['osm_id'], 'properties': props, 'geometry': mapping(geom)}


def preview(http, budget, args):
    kind, region = args.category, ''
    mask = box(*args.bbox) if args.bbox else None
    dates, features, skipped = [], [], 0
    if args.relation_id:
        rows, date = fetch(http, budget, admin(args.relation_id) + ';out geom 1;', 1)
        if not rows:
            raise SourceError('未找到该行政区，请按地名重新检索。', 404)
        dates.append(date)
        region = rows[0]['tags']['name'][:100]
        mask = polygon(rows[0])
        if kind == 'boundary':
            features.append(feature(rows[0], mask, kind))
    if kind == 'districts':
        rows, date = fetch(http, budget, children(args.relation_id, args.admin_level) + ';out geom 101;', 100)
        dates.append(date)
        features = [feature(r, polygon(r), kind) for r in rows]
    elif kind != 'boundary':
        rows, date = fetch(http, budget, thematic(args, mask.bounds), LIMIT)
        dates.append(date)
        shapely.prepare(mask)
        for row in rows:
            try:
                geom = clipped(row, kind, mask)
                if geom is not None:
                    features.append(feature(row, geom, kind))
            except (GEOSException, ValueError, KeyError, TypeError):
                skipped += 1
    if not features and skipped:
        raise SourceError(f'有 {skipped} 个无效要素，未获得可导入的几何。请更换范围。')
    if not features:
        raise SourceError('该范围没有可用要素，请调整范围、层级或类别。未创建空图层。', 404)
    name = (region + ' · ' if region else '') + CATEGORIES[kind]
    if kind == 'poi' and args.poi_type not in (None, 'all'):
        labels = {'hospital': '医院', 'school': '学校', 'university': '大学', 'food': '餐饮', 'shop': '商店',
                  'tourism': '旅游', 'transport': '公共交通', 'park': '公园', 'pharmacy': '药店', 'bank': '银行'}
        name += ' · ' + labels[args.poi_type]
    # The GeoJSON validator expects JSON arrays, not Shapely's coordinate tuples.
    collection = json.loads(json.dumps({'type': 'FeatureCollection', 'features': features}, allow_nan=False))
    descriptor = describe_collection(name, collection)
    descriptor.provenance = {
        'provider': 'OpenStreetMap', 'endpoint': ENDPOINT, 'attribution': CREDIT, 'license_url': COPYRIGHT,
        'query': args.model_dump(exclude_none=True), 'query_bbox': list(mask.bounds), 'region': region,
        'osm_timestamps': list(dict.fromkeys(d for d in dates if d)), 'crs': 'WGS84',
        'fetched_at': datetime.now(timezone.utc).isoformat(), 'skipped_invalid': skipped,
        'note': NOTES[kind] + '开放数据可能漏标，请核对覆盖情况。',
    }
    return descriptor, collection


def run_query(args):
    if not _gate.acquire(timeout=1):
        raise SourceError('公开数据服务正在处理其他请求，请稍后重试。', 429)
    try:
        http = transport()
        budget = Budget(http, 16 * 1024 * 1024)
        result = search(http, budget, args) if isinstance(args, Search) else preview(http, budget, args)
        budget.check()
        return result
    except (GEOSException, KeyError, TypeError, ValueError, IndexError, OverflowError, RecursionError, AttributeError) as exc:
        raise SourceError('上游数据不完整或几何未通过校验，未导入。请更换范围或稍后重试。') from exc
    finally:
        _gate.release()
