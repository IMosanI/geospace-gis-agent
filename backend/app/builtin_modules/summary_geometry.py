"""Shared dimensional measures for table intersections and spatial summaries."""
from ..coordinates import transform

DIMENSIONS = {'Point': 0, 'MultiPoint': 0, 'LineString': 1, 'MultiLineString': 1,
              'Polygon': 2, 'MultiPolygon': 2}
HOMOGENEOUS_HINT = {'x-geospace-homogeneous-geometry': True}
MEASURE_FIELDS = {0: 'point_count', 1: 'length_m', 2: 'area_m2'}
MEASURE_UNITS = {0: 'count', 1: 'm', 2: 'm2'}


def dimension(types):
    values = {DIMENSIONS[value] for value in types}
    if len(values) > 1:
        raise ValueError('每个输入图层需使用同一维度的点、线或面，不能混合维度')
    return next(iter(values), None)


def collection_dimension(geometries):
    return dimension(g.geom_type for g in geometries)


def descriptor_dimension(state):
    # Some upstream tools conservatively declare several possible dimensions;
    # defer the exact check until their concrete output is available.
    if not state.fields_known and state.collection is None:
        values = {DIMENSIONS[value] for value in state.descriptor.geometry_types}
        return next(iter(values)) if len(values) == 1 else None
    return dimension(state.descriptor.geometry_types)


def point_parts(geometry):
    if geometry.is_empty:
        return
    if geometry.geom_type == 'Point':
        yield geometry
    elif hasattr(geometry, 'geoms'):
        for part in geometry.geoms:
            yield from point_parts(part)


def measure(geometry, dim, forward=None):
    if geometry.is_empty:
        return 0
    if dim == 0:
        return sum(1 for _ in point_parts(geometry))
    projected = transform(forward, geometry) if forward is not None else geometry
    return float(projected.length if dim == 1 else projected.area)
