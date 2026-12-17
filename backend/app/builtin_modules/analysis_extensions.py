"""Basic proximity tables and polygon analysis, using registered project inputs."""
from collections import OrderedDict
from functools import partial
import json
from math import atan2, degrees, isfinite

from pydantic import Field
from shapely import STRtree
from shapely.ops import nearest_points, polygonize, unary_union
from ..coordinates import transform

from ..data import GEOMETRY_TYPES, MAX_FEATURES
from ..registry import Registration, SourceState, resolve_source
from ..schemas import DataRef, GeoToolSpec, StrictModel
from .basic_analysis import POLYGONS, append, attribute, fields_exist, geometries, metric_context, numeric_summary, typed_key
from .summary_geometry import (HOMOGENEOUS_HINT, MEASURE_FIELDS, MEASURE_UNITS,
                               collection_dimension, descriptor_dimension, measure)

MAX_PAIR_CHECKS = 1_000_000
POLYGON_HINT = {'x-geospace-geometry-types': sorted(POLYGONS)}


class NearTable(StrictModel):
    source: DataRef = Field(title='输入图层')
    overlay: DataRef = Field(title='邻近图层', json_schema_extra={'x-geospace-label': '邻近图层'})
    search_radius: float | None = Field(default=None, ge=0, le=1_000_000, strict=True,
                                        title='搜索半径（米，可不填）')
    closest_count: int = Field(default=1, ge=0, le=100, strict=True,
                              title='每个要素的近邻数量（0 表示全部）')
    include_locations: bool = Field(default=False, strict=True, title='包含最近位置坐标（WGS84）')
    include_angle: bool = Field(default=False, strict=True, title='包含方向角（东为 0°，北为 90°）')


class PolygonInput(StrictModel):
    source: DataRef = Field(json_schema_extra=POLYGON_HINT)


class PolygonPair(PolygonInput):
    overlay: DataRef = Field(json_schema_extra=POLYGON_HINT)


class PolygonNeighbors(PolygonInput):
    include_area_overlaps: bool = Field(default=False, strict=True, title='包含重叠面积关系')
    both_sides: bool = Field(default=True, strict=True, title='同时报告双向邻接关系')


class TabulateIntersection(StrictModel):
    source: DataRef = Field(title='分区图层', json_schema_extra={
        **HOMOGENEOUS_HINT, 'x-geospace-label': '分区图层'})
    overlay: DataRef = Field(title='类别图层', json_schema_extra={
        **HOMOGENEOUS_HINT, 'x-geospace-label': '类别图层', 'x-geospace-max-dimension-from': 'source'})
    zone_field: str | None = Field(default=None, title='分区字段（不选则逐要素）',
                                   json_schema_extra={'x-geospace-field-source': 'source'})
    class_field: str | None = Field(default=None, title='类别字段（不选则合为一类）',
                                    json_schema_extra={'x-geospace-field-source': 'overlay'})
    sum_field: str | None = Field(default=None, title='按交集比例分摊的数值字段',
                                  json_schema_extra={'x-geospace-field-source': 'overlay',
                                                     'x-geospace-numeric-field': True})


class CountOverlaps(PolygonInput):
    minimum_count: int = Field(default=1, ge=1, le=MAX_FEATURES, strict=True, title='最小重叠数')


TABLES = {'generate_near_table', 'polygon_neighbors', 'tabulate_intersection'}
POLYGON_OPERATIONS = {'polygon_neighbors', 'count_overlaps', 'update'}


def append_row(rows, row):
    if len(rows) >= MAX_FEATURES:
        raise ValueError('结果表超过 10000 行，请缩小范围、搜索半径或近邻数量')
    rows.append(row)


def table(rows, columns, metadata, notes):
    result = {'type': 'DatasetSummary', 'columns': columns, 'rows': rows,
              'metadata': {**metadata, 'row_count': len(rows), 'notes': notes}}
    # Arithmetic overflow must fail before an invalid numeric report is stored.
    json.dumps(result, allow_nan=False)
    return result


def identifier(collection, index):
    return collection['features'][index].get('id')


def near_candidates(tree, geometry, geometries_, own_index, radius, count):
    if radius == 0:
        return [int(j) for j in tree.query(geometry, predicate='intersects') if int(j) != own_index]
    if count == 1:
        options = {'all_matches': True, 'max_distance': radius}
        matches = [int(j) for j in tree.query_nearest(geometry, **options) if int(j) != own_index]
        if not matches and own_index is not None:
            # Exclude equal geometries only after checking all zero-distance
            # matches, so distinct coincident records remain valid neighbors.
            matches = list(map(int, tree.query_nearest(geometry, exclusive=True, **options)))
        return matches
    if radius is not None:
        return [int(j) for j in tree.query(geometry, predicate='dwithin', distance=radius)
                if int(j) != own_index]
    return [j for j in range(len(geometries_)) if j != own_index]


def generate_near_table(data, source, overlay, left, right, metadata):
    columns = ['source_index', 'source_id', 'near_index', 'near_id', 'distance_m', 'near_rank']
    if data.include_locations:
        columns += ['from_x', 'from_y', 'near_x', 'near_y']
    if data.include_angle:
        columns += ['near_angle']
    rows = []
    notes = '距离使用同一 UTM 分区，单位米；同一输入资源排除自身记录，等距按邻近要素序号排序。'
    if data.include_locations:
        notes += ' 最近位置坐标为 WGS84 经度、纬度。'
    if not left or not right:
        return table(rows, columns, metadata, notes)
    crs, forward, backward = metric_context([source, overlay])
    a = [transform(forward, g) for g in left]
    b = [transform(forward, g) for g in right]
    tree = STRtree(b)
    checked = 0
    same = data.source == data.overlay
    for i, geometry in enumerate(a):
        candidates = near_candidates(tree, geometry, b, i if same else None,
                                     data.search_radius, data.closest_count)
        checked += len(candidates)
        if checked > MAX_PAIR_CHECKS:
            raise ValueError('候选要素对过多，请设置较小搜索半径或近邻数量')
        matches = sorted((float(geometry.distance(b[j])), j) for j in candidates)
        if data.search_radius is not None:
            matches = [(distance, j) for distance, j in matches if distance <= data.search_radius]
        if data.closest_count:
            matches = matches[:data.closest_count]
        for rank, (distance, j) in enumerate(matches, 1):
            row = {'source_index': i, 'source_id': identifier(source, i),
                   'near_index': j, 'near_id': identifier(overlay, j),
                   'distance_m': distance, 'near_rank': rank}
            if data.include_locations or data.include_angle:
                start, end = nearest_points(geometry, b[j])
                if data.include_locations:
                    row.update(zip(['from_x', 'from_y', 'near_x', 'near_y'],
                                   [*backward(start.x, start.y), *backward(end.x, end.y)]))
                if data.include_angle:
                    row['near_angle'] = 0.0 if distance == 0 else degrees(atan2(end.y-start.y, end.x-start.x))
            append_row(rows, row)
    return table(rows, columns, {**metadata, 'calculation_crs': crs.to_string(),
                                 'distance_unit': 'm', 'self_records_excluded': same}, notes)


def count_nodes(geometry):
    if geometry.is_empty:
        return 0
    if geometry.geom_type == 'Point':
        return 1
    if hasattr(geometry, 'geoms'):
        return sum(count_nodes(part) for part in geometry.geoms)
    return 0


def polygon_neighbors(data, source, left, metadata):
    columns = ['source_index', 'source_id', 'neighbor_index', 'neighbor_id', 'length_m', 'node_count']
    if data.include_area_overlaps:
        columns += ['area_m2']
    rows = []
    notes = '逐要素报告共享边长和边界交点数；长度为米，面积为平方米。只接触端点的面也可成为邻居。'
    if not left:
        return table(rows, columns, metadata, notes)
    crs, forward, _ = metric_context([source])
    tree = STRtree(left)
    checked = 0
    for i, geometry in enumerate(left):
        for j in sorted(map(int, tree.query(geometry, predicate='intersects'))):
            if j <= i:
                continue
            checked += 1
            if checked > MAX_PAIR_CHECKS:
                raise ValueError('面邻接候选过多，请缩小分析范围')
            # Preserve topology before projection, including shared edges whose
            # two input rings use different intermediate vertices.
            boundary = geometry.boundary.intersection(left[j].boundary)
            length = float(transform(forward, boundary).length)
            nodes = count_nodes(boundary)
            area = float(transform(forward, geometry.intersection(left[j])).area) if data.include_area_overlaps else 0
            if not (length > 0 or nodes or area > 0):
                continue
            for start, end in [(i, j), (j, i)] if data.both_sides else [(i, j)]:
                row = {'source_index': start, 'source_id': identifier(source, start),
                       'neighbor_index': end, 'neighbor_id': identifier(source, end),
                       'length_m': length, 'node_count': nodes}
                if data.include_area_overlaps:
                    row['area_m2'] = area
                append_row(rows, row)
    return table(rows, columns, {**metadata, 'calculation_crs': crs.to_string(),
                                 'both_sides': data.both_sides}, notes)


def tabulate_intersection(data, source, overlay, left, right, metadata):
    zone_dim, class_dim = collection_dimension(left), collection_dimension(right)
    if zone_dim is not None and class_dim is not None and class_dim > zone_dim:
        raise ValueError('类别图层维度不能高于分区图层：点 ≤ 线 ≤ 面')
    fields_exist(source, data.zone_field)
    fields_exist(overlay, data.class_field, data.sum_field)
    if data.sum_field is not None:
        for feature in overlay['features']:
            value = attribute(feature).get(data.sum_field)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value)):
                raise ValueError('分摊字段必须为有限数值或空值：'+data.sum_field)
    dim = 2 if class_dim is None else class_dim
    measure_field = MEASURE_FIELDS[dim]
    columns = ['zone_value', 'class_value', measure_field, 'percentage', 'feature_count']
    if data.sum_field is not None:
        columns += ['apportioned_sum']
    same_dimension = zone_dim == class_dim
    notes = ('交集按'+{0:'点数',1:'长度（米）',2:'面积（平方米）'}[dim]+'汇总；百分比以'
             +('分区总量' if same_dimension else '类别总量')+'为分母。重叠记录累加，百分比可能超过 100%。'
             '相交数值按每条类别记录的交集比例分摊；点含边界，线、面仅统计正长度、正面积。')
    metadata = {**metadata, 'zone_dimension': zone_dim, 'class_dimension': class_dim,
                'measure_field': measure_field, 'measure_unit': MEASURE_UNITS[dim],
                'percentage_basis': 'zone' if same_dimension else 'class'}
    if not left or not right:
        return table([], columns, metadata, notes)
    crs, forward, _ = metric_context([source, overlay]) if dim > 0 else (None, None, None)
    zone_keys, zones, zone_totals = [], {}, {}
    for i, geometry in enumerate(left):
        value = attribute(source['features'][i]).get(data.zone_field) if data.zone_field is not None else i
        key = typed_key(value) if data.zone_field is not None else ('index', i)
        zone_keys.append(key)
        zones[key] = value
        if same_dimension:
            zone_totals[key] = zone_totals.get(key, 0) + measure(geometry, dim, forward)
    classes = [attribute(feature).get(data.class_field) if data.class_field is not None else None
               for feature in overlay['features']]
    class_keys = [typed_key(value) for value in classes]
    class_measures = [measure(geometry, dim, forward) for geometry in right]
    class_totals = {}
    for key, amount in zip(class_keys, class_measures):
        class_totals[key] = class_totals.get(key, 0) + amount
    tree = STRtree(right)
    rows = OrderedDict()
    checked = 0
    for i, geometry in enumerate(left):
        for j in sorted(map(int, tree.query(geometry, predicate='intersects'))):
            checked += 1
            if checked > MAX_PAIR_CHECKS:
                raise ValueError('相交候选过多，请缩小分析范围')
            amount = measure(geometry.intersection(right[j]), dim, forward)
            if amount <= 0:
                continue
            key = (zone_keys[i], class_keys[j])
            if key not in rows:
                if len(rows) >= MAX_FEATURES:
                    raise ValueError('结果表超过 10000 行，请选择分组字段或缩小范围')
                rows[key] = {'zone_value': zones[zone_keys[i]], 'class_value': classes[j],
                             measure_field: 0, 'percentage': 0.0, 'feature_count': 0}
                if data.sum_field is not None:
                    rows[key]['apportioned_sum'] = None
            row = rows[key]
            row[measure_field] += amount
            row['feature_count'] += 1
            denominator = zone_totals[zone_keys[i]] if same_dimension else class_totals[class_keys[j]]
            row['percentage'] = row[measure_field] / denominator * 100
            if data.sum_field is not None:
                value = attribute(overlay['features'][j]).get(data.sum_field)
                if value is not None:
                    row['apportioned_sum'] = (row['apportioned_sum'] or 0) + value * min(1., amount/class_measures[j])
    return table(list(rows.values()), columns, {**metadata, 'calculation_crs': crs.to_string() if crs is not None else 'EPSG:4326',
                                                'zone_field': data.zone_field, 'class_field': data.class_field,
                                                'sum_field': data.sum_field}, notes)


def count_overlaps(data, source, left, metadata):
    output = []
    if len(left) > 2000:
        raise ValueError('重叠计数最多处理 2000 个输入面')
    tree = STRtree(left)
    for cell in polygonize(unary_union([g.boundary for g in left])):
        owners = sorted(map(int, tree.query(cell.representative_point(), predicate='within')))
        if len(owners) >= data.minimum_count:
            append(output, cell, {'overlap_count': len(owners)}, source_indices=owners)
    return {'type': 'FeatureCollection', 'features': output,
            'metadata': {**metadata, 'matched_count': len(output), 'count_field': 'overlap_count',
                         'minimum_count': data.minimum_count}}


def update_polygons(source, overlay, left, right, metadata):
    if len(left)+len(right) > 2000:
        raise ValueError('面更新最多处理 2000 个输入面')
    fields = sorted({key for feature in source['features'] for key in attribute(feature)})
    mask = unary_union(right)
    output = []
    for i, (feature, geometry) in enumerate(zip(source['features'], left)):
        append(output, geometry.difference(mask), attribute(feature), source_index=i,
               source_id=feature.get('id'), source_slot='source')
    for j, (feature, geometry) in enumerate(zip(overlay['features'], right)):
        append(output, geometry, {field: attribute(feature).get(field) for field in fields},
               source_index=j, source_id=feature.get('id'), source_slot='overlay')
    return {'type': 'FeatureCollection', 'features': output,
            'metadata': {**metadata, 'matched_count': len(output), 'retained_fields': fields,
                         'keep_borders': True}}


def calculate(operation, data, source, overlay=None):
    allowed = POLYGONS if operation in POLYGON_OPERATIONS else GEOMETRY_TYPES
    left = geometries(source, allowed)
    right = geometries(overlay, allowed) if overlay is not None else []
    metadata = {'operation': operation, 'source_count': len(left), 'calculation_crs': 'EPSG:4326'}
    if overlay is not None:
        metadata['overlay_count'] = len(right)
    if operation == 'generate_near_table':
        return generate_near_table(data, source, overlay, left, right, metadata)
    if operation == 'polygon_neighbors':
        return polygon_neighbors(data, source, left, metadata)
    if operation == 'tabulate_intersection':
        return tabulate_intersection(data, source, overlay, left, right, metadata)
    metadata['output_crs'] = 'EPSG:4326'
    if operation == 'count_overlaps':
        return count_overlaps(data, source, left, metadata)
    if operation == 'update':
        return update_polygons(source, overlay, left, right, metadata)
    raise ValueError('Unknown basic analysis operation')


def execute(operation, data, store):
    _, source, parent = resolve_source(store, data.source)
    parents = [parent]
    overlay = None
    if hasattr(data, 'overlay'):
        _, overlay, parent = resolve_source(store, data.overlay)
        parents.append(parent)
    return calculate(operation, data, source, overlay), parents


def preflight(operation, data, sources):
    allowed = POLYGONS if operation in POLYGON_OPERATIONS else GEOMETRY_TYPES
    for name, state in sources.items():
        if set(state.descriptor.geometry_types)-allowed:
            raise ValueError('输入图层的几何类型不适用于此工具：'+name)
        if state.collection is not None:
            geometries(state.collection, allowed)
    if operation == 'tabulate_intersection':
        zone_dim = descriptor_dimension(sources['source'])
        class_dim = descriptor_dimension(sources['overlay'])
        if zone_dim is not None and class_dim is not None and class_dim > zone_dim:
            raise ValueError('类别图层维度不能高于分区图层：点 ≤ 线 ≤ 面')
        for slot, field in [('source', data.zone_field), ('overlay', data.class_field), ('overlay', data.sum_field)]:
            state = sources[slot]
            if field is not None and state.fields_known and field not in {f.name for f in state.descriptor.fields}:
                raise ValueError('输入字段不存在：'+field)
        if data.sum_field is not None:
            overlay = sources['overlay']
            info = next((field for field in overlay.descriptor.fields if field.name == data.sum_field), None)
            if overlay.fields_known and info is not None and info.type not in {'number', 'mixed', 'null'}:
                raise ValueError('分摊字段必须为数值或空值：'+data.sum_field)
            if overlay.collection is not None:
                numeric_summary(overlay.collection['features'], data.sum_field)
    descriptor = sources['source'].descriptor.model_copy(update={
        'geometry_types': [] if operation in TABLES else sorted(POLYGONS), 'fields': []})
    return SourceState(descriptor, fields_known=False)


def eligible(operation, primary, secondary):
    allowed = POLYGONS if operation in POLYGON_OPERATIONS else GEOMETRY_TYPES
    if primary is None or set(primary.geometry_types)-allowed:
        return False
    if operation == 'tabulate_intersection' and secondary is not None:
        from .summary_geometry import dimension
        try:
            a, b = dimension(primary.geometry_types), dimension(secondary.geometry_types)
            if a is not None and b is not None and b > a:
                return False
        except ValueError:
            return False
    return operation not in {'generate_near_table', 'tabulate_intersection', 'update'} or (
        secondary is not None and not set(secondary.geometry_types)-allowed)


TOOLS = [
    ('generate_near_table', '生成近邻表', '按米制距离生成一个或多个近邻记录，支持搜索半径、最近位置与方向角。', NearTable,
     ['Generate Near Table', '近邻表', '邻近表', 'Point Distance', '点距离表', 'nearest neighbors']),
    ('polygon_neighbors', '面邻接表', '统计每对相邻面的共享边长、边界交点及可选重叠面积，输出关系表。', PolygonNeighbors,
     ['Polygon Neighbors', '多边形邻域', '面邻居', '邻接关系', '共享边界']),
    ('tabulate_intersection', '交集制表', '按分区与类别汇总点数、相交线长或面积、占比及可选数值分摊；类别维度不得高于分区。', TabulateIntersection,
     ['Tabulate Intersection', '交叉制表', '面积交叉表', '分类面积统计', '点交集制表', '线交集制表']),
    ('count_overlaps', '重叠面计数', '将一个面图层平面分区，输出每个区域的重叠要素数，可设最小重叠数。', CountOverlaps,
     ['Count Overlapping Features', '重叠计数', '重叠次数', '覆盖次数']),
    ('update', '面更新', '用更新面替换输入面的对应区域，保留输入字段；更新面可扩展原范围。', PolygonPair,
     ['Update', '更新叠加', '覆盖更新', '面替换']),
]


def definitions():
    result = []
    for operation, name, description, model, aliases in TOOLS:
        kind = 'DatasetSummary' if operation in TABLES else 'FeatureCollection'
        spec = GeoToolSpec(id='vector.'+operation, name=name, description=description,
                           input_schema=model.model_json_schema(), version='1.1.0' if operation == 'tabulate_intersection' else '1.0.0', output_kind=kind,
                           output_media_type='application/json' if operation in TABLES else 'application/geo+json',
                           localizations={'zh-CN': {'name': name, 'description': description, 'aliases': aliases}})
        slots = ('source', 'overlay') if 'overlay' in model.model_fields else ('source',)
        result.append(Registration(spec, model, partial(execute, operation), slots,
                                   partial(preflight, operation), partial(eligible, operation)))
    return result
