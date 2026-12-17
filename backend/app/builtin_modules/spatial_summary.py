"""Summarize within polygons or metric buffers, using one shared calculation."""
from functools import partial
from typing import Annotated

from pydantic import Field, model_validator
from shapely import STRtree
from ..coordinates import transform

from ..data import MAX_FEATURES
from ..geometry import checked_collection
from ..registry import Registration, SourceState
from ..schemas import DataRef, GeoToolSpec
from .basic_analysis import (POLYGONS, SummarizeWithin, append, attribute, execute,
                             extra_fields, fields_exist, geometries, metric_context, numeric_summary)
from .summary_geometry import (MEASURE_FIELDS, MEASURE_UNITS,
                               collection_dimension, descriptor_dimension, dimension, measure, point_parts)

MAX_PAIR_CHECKS = 1_000_000


class SummarizeNearby(SummarizeWithin):
    source: DataRef = Field(title='中心图层', json_schema_extra={'x-geospace-label': '中心图层'})
    distances: list[Annotated[float, Field(strict=True, gt=0, le=100_000)]] = Field(
        min_length=1, max_length=20, title='邻近距离列表（米）',
        json_schema_extra={'x-geospace-label': '邻近距离列表（米）'})

    @model_validator(mode='after')
    def ordered(self):
        if self.distances != sorted(set(self.distances)):
            raise ValueError('邻近距离必须为严格递增的正数，单位米，最大 100000 米')
        return self


def numeric_field(collection, field):
    fields_exist(collection, field)
    if field is not None:
        numeric_summary(collection['features'], field)


def summary_eligible(operation, primary, secondary):
    if primary is None or secondary is None:
        return False
    if operation == 'summarize_within' and set(primary.geometry_types)-POLYGONS:
        return False
    try:
        dimension(secondary.geometry_types)
    except ValueError:
        return False
    return True


def summary_preflight(operation, data, sources):
    source, overlay = sources['source'], sources['overlay']
    if operation == 'summarize_within' and set(source.descriptor.geometry_types)-POLYGONS:
        raise ValueError('输入图层需为面图层')
    descriptor_dimension(overlay)
    if data.field is not None and overlay.fields_known:
        field = next((field for field in overlay.descriptor.fields if field.name == data.field), None)
        if field is None:
            raise ValueError('汇总字段不存在：'+data.field)
        if field.type not in {'number', 'mixed', 'null'}:
            raise ValueError('汇总字段必须为数值或空值：'+data.field)
    if overlay.collection is not None:
        collection_dimension(geometries(overlay.collection))
        numeric_field(overlay.collection, data.field)
    return SourceState(source.descriptor.model_copy(update={
        'geometry_types': sorted(POLYGONS) if operation == 'summarize_nearby' else source.descriptor.geometry_types,
        'fields': []}), fields_known=False)


def calculate_summary(operation, data, source, overlay):
    nearby = operation == 'summarize_nearby'
    left = geometries(source, None if nearby else POLYGONS)
    right = geometries(overlay)
    dim = collection_dimension(right)
    numeric_field(overlay, data.field)
    if nearby and len(left)*len(data.distances) > MAX_FEATURES:
        raise ValueError('邻近汇总区域超过 10000 个，请减少中心要素或距离数量')
    crs, forward, backward = (None, None, None)
    if nearby or dim in (1, 2) and left and right:
        crs, forward, backward = metric_context([source, overlay])
    # Within: intersect in original coordinates to retain exact shared borders.
    # Nearby: buffers and intersections share one metric coordinate system.
    a = [transform(forward, g) for g in left] if nearby else left
    b = [transform(forward, g) for g in right] if nearby else right
    measure_forward = None if nearby else forward
    totals = [measure(g, dim, measure_forward) for g in b]
    tree = STRtree(b)
    keys = ['count', 'sum', 'mean', 'min', 'max', 'std', 'valid_count']
    if dim is not None:
        keys.append(MEASURE_FIELDS[dim])
    if nearby:
        keys.append('distance_m')
    extra = extra_fields(source, keys)
    output, checked = [], 0
    for i, (feature, geometry) in enumerate(zip(source['features'], a)):
        for radius in data.distances if nearby else [None]:
            region = geometry.buffer(radius, quad_segs=64) if nearby else geometry
            candidates = sorted(map(int, tree.query(geometry if nearby else region,
                predicate='dwithin' if nearby else 'intersects', **({'distance': radius} if nearby else {}))))
            checked += len(candidates)
            if checked > MAX_PAIR_CHECKS:
                raise ValueError('汇总候选要素对超过 1000000，请缩小范围或邻近距离')
            matches, portions, values = [], [], []
            for j in candidates:
                # GEOS dwithin includes the exact radius, whereas polygonal
                # circle approximations can exclude points on intermediate arcs.
                amount = (sum(1 for point in point_parts(b[j]) if geometry.distance(point) <= radius)
                          if nearby and dim == 0 else measure(region.intersection(b[j]), dim, measure_forward))
                if amount <= 0:
                    continue
                matches.append(j)
                portions.append(amount)
                if data.field is not None:
                    value = attribute(overlay['features'][j]).get(data.field)
                    if value is not None:
                        fraction = min(1., amount/totals[j]) if data.proportional else 1.
                        values.append({'properties': {'value': value*fraction}})
            if not matches and not data.keep_all:
                continue
            props = {**attribute(feature), extra['count']: len(matches)}
            if dim is not None:
                props[extra[MEASURE_FIELDS[dim]]] = sum(portions)
            if data.field is not None:
                statistics = numeric_summary(values, 'value')
                props.update({extra['valid_count' if key == 'count' else key]: value for key, value in statistics.items()})
            if nearby:
                props[extra['distance_m']] = radius
            append(output, transform(backward, region) if nearby else region, props,
                   source_index=i, source_id=feature.get('id'), matched_indices=matches,
                   **({'distance_m': radius} if nearby else {}))
    notes = ('点含边界；线、面仅统计区域内的正长度、正面积，重叠区域独立计数。'
             '数值空值不参与统计；均值、最值、总体标准差基于每条命中记录的'
             + ('相交比例分摊值。' if data.proportional else '完整属性值。'))
    if nearby:
        notes += ' 邻近范围为 UTM 直线距离缓冲面；同资源汇总包含自身，多个距离分别累计。'
    return checked_collection({'type': 'FeatureCollection', 'features': output, 'metadata': {
        'operation': operation, 'source_count': len(left), 'overlay_count': len(right),
        'matched_count': len(output), 'output_crs': 'EPSG:4326',
        'calculation_crs': crs.to_string() if crs is not None else 'EPSG:4326',
        'summary_dimension': dim, 'measure_field': MEASURE_FIELDS.get(dim),
        'measure_unit': MEASURE_UNITS.get(dim), 'statistics_fields': extra,
        'statistic_basis': 'apportioned_values' if data.proportional else 'whole_features',
        'keep_all': data.keep_all, 'notes': notes,
        **({'distances_m': data.distances, 'buffer_quad_segs': 64} if nearby else {})}})


def definitions():
    name = '邻近汇总'
    description = '按米制直线距离生成一个或多个缓冲区，汇总其中的点数、线长、面积及数值属性。'
    spec = GeoToolSpec(id='vector.summarize_nearby', name=name, description=description,
        version='1.0.0', input_schema=SummarizeNearby.model_json_schema(),
        output_kind='FeatureCollection', output_media_type='application/geo+json',
        localizations={'zh-CN': {'name': name, 'description': description,
            'aliases': ['Summarize Nearby', '周边汇总', '邻近统计', '缓冲区统计']}})
    return [Registration(spec, SummarizeNearby, partial(execute, 'summarize_nearby'),
        ('source', 'overlay'), partial(summary_preflight, 'summarize_nearby'),
        partial(summary_eligible, 'summarize_nearby'))]
