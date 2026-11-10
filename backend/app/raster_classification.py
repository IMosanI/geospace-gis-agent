"""Reproducible natural breaks and categorical governance units."""
from functools import partial
import math

import numpy as np
from pydantic import Field
from pyproj import CRS, Transformer
from rasterio.features import shapes
from affine import Affine
from shapely.geometry import mapping, shape
from shapely.ops import transform, unary_union

from .schemas import StrictModel, GeoToolSpec
from .resource_models import RasterRef
from .registry import Registration, SourceState, resolve_raster
from .raster_core import opened, band_values, area
from .raster_tools import generated
from .data import describe_collection, MAX_FEATURES
from .geometry import checked_collection


class Jenks(StrictModel):
    source: RasterRef
    band: int = Field(default=1, ge=1, le=16, strict=True)
    classes: int = Field(default=3, ge=2, le=12, strict=True, title='分类数')
    sample_size: int = Field(default=1000, ge=100, le=2000, strict=True, title='最大样本数', description='按排序后等频位置确定性采样；小于此数时使用全部有效值。')
    mask: RasterRef | None = Field(default=None, title='共同有效区栅格（可选）', description='使用其第一波段有效掩膜，不按像元值是否为零筛选；必须与来源网格完全一致。')


class Governance(StrictModel):
    source: RasterRef
    band: int = Field(default=1, ge=1, le=16, strict=True)
    cell_size: float = Field(default=2000., gt=0, allow_inf_nan=False, strict=True, title='治理网格边长（米）', description='从来源左上角对齐；必须是两个方向像元尺寸的整数倍。')


def natural_breaks(values, classes, sample_size):
    """Minimize within-class squared error over an ordered quantile sample.

    Dynamic programming over contiguous intervals, with prefix sums for their
    cost. Breaks are observed upper bounds, not interpolated thresholds.
    """
    ordered = np.sort(np.asarray(values, dtype='float64'))
    if not len(ordered): raise ValueError('自然断点来源没有有效像元')
    sample = ordered[np.linspace(0, len(ordered)-1, min(sample_size, len(ordered)), dtype=int)]
    unique, weights = np.unique(sample, return_counts=True)
    count = len(unique)
    classes = min(classes, count)
    if classes == 1: return [float(ordered[-1])], len(sample)
    # Scale first to keep prefix-sum variance stable for large offsets.
    magnitude = max(abs(float(unique[0])), abs(float(unique[-1])), 1.)
    scaled = unique / magnitude
    scaled = scaled - scaled[0]
    w = np.r_[0., np.cumsum(weights)]
    s = np.r_[0., np.cumsum(scaled * weights)]
    q = np.r_[0., np.cumsum(scaled * scaled * weights)]
    costs = np.full((classes+1, count+1), np.inf)
    starts = np.zeros((classes+1, count+1), dtype='int32')
    costs[0, 0] = 0.
    for groups in range(1, classes+1):
        for end in range(groups, count+1):
            begin = np.arange(groups-1, end)
            weight = w[end] - w[begin]
            variance = np.maximum(0., q[end]-q[begin] - (s[end]-s[begin])**2/weight)
            options = costs[groups-1, begin] + variance
            at = int(np.argmin(options))
            starts[groups, end] = begin[at]
            costs[groups, end] = options[at]
    breaks = [float(ordered[-1])]
    end = count
    for groups in range(classes, 1, -1):
        end = int(starts[groups, end])
        breaks.append(float(unique[end-1]))
    return list(reversed(breaks)), len(sample)


def same_grid(a, b):
    return a.crs == b.crs and a.width == b.width and a.height == b.height and tuple(a.transform) == tuple(b.transform)


def governance_layout(crs, affine, width, height, size):
    crs = CRS.from_user_input(crs)
    if not crs.is_projected or any(abs(axis.unit_conversion_factor-1.) > 1e-9 for axis in crs.axis_info[:2]):
        raise ValueError('治理单元统计需要以米为单位的投影坐标系；请先统一栅格网格')
    if affine.b or affine.d or affine.a <= 0 or affine.e >= 0:
        raise ValueError('治理单元统计需要无旋转、北向朝上的栅格')
    ratios = (size/affine.a, size/-affine.e)
    if any(not math.isfinite(v) or v < 1 or not math.isclose(v, round(v), rel_tol=0, abs_tol=1e-8) for v in ratios):
        raise ValueError('治理网格边长必须是来源两个方向像元大小的整数倍')
    cols, rows = (int(round(v)) for v in ratios)
    if math.ceil(width/cols)*math.ceil(height/rows) > MAX_FEATURES:
        raise ValueError('治理单元超过 10000 个；请增大网格边长或裁剪来源')
    return rows, cols


def jenks(data, store):
    descriptor, blob, parent = resolve_raster(store, data.source)
    sources = [parent]
    with opened(blob) as ds:
        values, valid = band_values(ds, data.band)
        if data.mask is not None:
            _, mask_blob, mask_parent = resolve_raster(store, data.mask)
            with opened(mask_blob) as mask:
                if not same_grid(ds, mask): raise ValueError('共同有效区与来源网格不一致；请先统一栅格网格')
                _, selected = band_values(mask, 1)
                valid &= selected
            sources.append(mask_parent)
        breaks, sample_count = natural_breaks(values[valid], data.classes, data.sample_size)
        classes = np.searchsorted(breaks, values, side='left') + 1
        counts = [int(np.sum(valid & (classes == i))) for i in range(1, len(breaks)+1)]
        rows = []
        minimum = float(values[valid].min())
        for index, upper in enumerate(breaks):
            surface, method = area(valid & (classes == index+1), ds.transform, ds.crs)
            rows.append({'class': index+1, 'lower': minimum if index == 0 else breaks[index-1], 'upper': upper,
                         'count': counts[index], 'area_km2': surface/1e6})
        report = {'columns': list(rows[0]), 'rows': rows, 'metadata': {'notes': '第一类包含最小值，其后为左开右闭区间；不跨越 NoData。样本由排序后的等频位置确定性选取。'}}
        metadata = {'operation': 'jenks', 'requested_classes': data.classes, 'effective_classes': len(breaks),
                    'breaks': breaks, 'class_counts': counts, 'valid_count': int(valid.sum()), 'sample_count': sample_count,
                    'sample_policy': 'sorted equal-frequency positions including endpoints',
                    'interval_policy': 'upper-inclusive; first class includes minimum',
                    'mask_policy': 'source validity intersect optional mask first-band validity',
                    'sources': sources, 'calibrated_once': True, 'area_method': method, 'report': report}
        result = generated(classes, valid, ds, descriptor, parent, ('自然断点 / '+descriptor.name)[:200], 'generic', metadata)
        # The mask is a real input, retained in both result and run provenance.
        from dataclasses import replace
        return replace(result, sources=sources)


def governance(data, store):
    descriptor, blob, parent = resolve_raster(store, data.source)
    with opened(blob) as ds:
        rows, cols = governance_layout(ds.crs, ds.transform, ds.width, ds.height, data.cell_size)
        values, valid = band_values(ds, data.band)
        selected = values[valid]
        if np.any(selected != np.rint(selected)) or np.any(selected < 0) or np.any(selected > 65535):
            raise ValueError('治理来源必须是 0–65535 的整数短板位编码；NoData 除外')
        project = Transformer.from_crs(ds.crs, 'EPSG:4326', always_xy=True).transform
        pixel_area = abs(ds.transform.a * ds.transform.e)
        features, groups = [], {}
        for row in range(0, ds.height, rows):
            for col in range(0, ds.width, cols):
                mask = valid[row:row+rows, col:col+cols]
                codes = values[row:row+rows, col:col+cols][mask].astype('int64')
                if not codes.size: continue
                unique, counts = np.unique(codes, return_counts=True)
                at = int(np.argmax(counts))
                dominant = int(unique[at]); category = dominant.bit_count()
                affine = ds.transform * Affine.translation(col, row)
                geometry = unary_union([shape(g) for g, _ in shapes(mask.astype('uint8'), mask=mask, transform=affine)])
                surface = int(codes.size) * pixel_area/1e6
                group = groups.setdefault(category, {'shortboard_count': category, 'grids': 0, 'valid_km2': 0.})
                group['grids'] += 1; group['valid_km2'] += surface
                features.append({'type': 'Feature', 'id': f'{row//rows}-{col//cols}', 'geometry': mapping(transform(project, geometry)),
                                 'properties': {'grid_row': row//rows, 'grid_col': col//cols, 'dominant_code': dominant,
                                                'shortboard_count': category, 'valid_cells': int(codes.size), 'valid_km2': surface,
                                                'dominant_fraction': float(counts[at]/codes.size)}})
        summary = [groups[key] for key in sorted(groups)]
        metadata = {'operation': 'governance_grid', 'source_crs': ds.crs.to_string(), 'cell_size_m': data.cell_size,
                    'origin': [ds.transform.c, ds.transform.f], 'valid_count': int(valid.sum()), 'grid_count': len(features),
                    'valid_area_km2': int(valid.sum())*pixel_area/1e6, 'calibrated_once': True,
                    'rule': 'dominant exact bit code; ties use smallest code; bit count after mode; geometry and area from valid pixels',
                    'report': {'columns': ['shortboard_count', 'grids', 'valid_km2'], 'rows': summary,
                               'metadata': {'notes': '先取精确位编码的众数，再统计其置位数；并列选择较小编码。边缘与空洞按实际有效像元计算面积。'}}}
        return checked_collection({'type': 'FeatureCollection', 'features': features, 'metadata': metadata}), [parent]


def preflight(operation, data, sources):
    descriptor = sources['source'].descriptor
    if data.band > descriptor.count: raise ValueError('波段编号超出来源范围')
    if operation == 'governance_grid':
        governance_layout(descriptor.crs, Affine(*descriptor.transform), descriptor.width, descriptor.height, data.cell_size)
        empty = describe_collection('治理单元', {'type': 'FeatureCollection', 'features': []})
        return SourceState(empty.model_copy(update={'geometry_types': ['Polygon', 'MultiPolygon']}), fields_known=False)
    if data.mask is not None:
        other = sources['mask'].descriptor
        if not same_grid(descriptor, other): raise ValueError('共同有效区与来源网格不一致；请先统一栅格网格')
    first = descriptor.bands[0].model_copy(update={'index': 1, 'scale': 1., 'offset': 0., 'dtype': 'float32', 'minimum': 1., 'maximum': float(data.classes)})
    return SourceState(descriptor.model_copy(update={'count': 1, 'bands': [first], 'role': 'generic'}), fields_known=False)


def definitions():
    result = []
    for operation, name, model, handler, description in [
        ('jenks', '自然断点分级', Jenks, jenks, '确定性 Fisher–Jenks 自然断点；输出分类栅格、分界、像元数量和面积报告，可限定共同有效区。'),
        ('governance_grid', '治理单元统计', Governance, governance, '将整数短板位编码聚合到较粗网格，统计主导编码、短板数与实际有效面积，并输出分组报告。'),
    ]:
        vector = operation == 'governance_grid'
        spec = GeoToolSpec(id='raster.'+operation, name=name, description=description, input_schema=model.model_json_schema(), version='1.0.0',
                           output_kind='FeatureCollection' if vector else 'RasterResult', output_media_type='application/geo+json' if vector else 'application/json')
        slots = ('source',) if vector else ('source', 'mask')
        result.append(Registration(spec, model, handler, slots, partial(preflight, operation), reference_types={key: 'raster' for key in slots},
                                   eligibility_context=lambda context: context.get('raster') is not None))
    return result
