"""Reproducible natural breaks, Otsu thresholding, change matrices and governance units."""
from contextlib import ExitStack
from functools import partial
import math
import colorsys
from typing import Literal

import numpy as np
from pydantic import Field, field_validator, model_validator
from pyproj import CRS, Transformer
from rasterio.features import shapes
from affine import Affine
from shapely.geometry import mapping, shape
from shapely.ops import unary_union
from .coordinates import transform

from .schemas import StrictModel, GeoToolSpec
from .json_values import finite_web_number
from .resource_models import RasterRef
from .registry import Registration, SourceState, StagedResult, resolve_raster
from . import windowed_rasters as tiled
from .raster_core import opened, band_values, area, encode, describe, analysis_tags, QUALITATIVE_RGB
from .raster_tools import generated
from .raster_algebra import GridInput
from .raster_grid import grid_from, same_grid as same_analysis_grid, target_grid, aligned_band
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


class Otsu(StrictModel):
    source: RasterRef
    band: int = Field(default=1, ge=1, le=16, strict=True)
    bins: int = Field(default=256, ge=16, le=1024, strict=True, title='直方图分箱数')
    direction: Literal['above', 'below'] = Field(default='above', title='提取方向', description='above：大于等于阈值取 1（适用于 MNDWI/NDWI 提取水体）；below：小于等于阈值取 1。')
    value_min: float | None = Field(default=None, allow_inf_nan=False, title='统计值域下限（可选）')
    value_max: float | None = Field(default=None, allow_inf_nan=False, title='统计值域上限（可选）')

    @field_validator('value_min', 'value_max', mode='before')
    @classmethod
    def finite_bound(cls, value):
        if value is not None and not finite_web_number(value):
            raise ValueError('值域范围必须是有限实数')
        return value

    @model_validator(mode='after')
    def ordered_bounds(self):
        if self.value_min is not None and self.value_max is not None and self.value_min >= self.value_max:
            raise ValueError('统计值域下限必须小于上限')
        return self


class ChangeMatrix(GridInput):
    before: RasterRef = Field(title='前期分类或掩膜图层')
    after: RasterRef = Field(title='后期分类或掩膜图层')
    before_band: int = Field(default=1, ge=1, le=16, strict=True)
    after_band: int = Field(default=1, ge=1, le=16, strict=True)
    resampling: Literal['nearest'] = 'nearest'


def natural_breaks(values, classes, sample_size, *, presorted=False):
    """Minimize within-class squared error over an ordered quantile sample.

    Dynamic programming over contiguous intervals, with prefix sums for their
    cost. Breaks are observed upper bounds, not interpolated thresholds.
    """
    ordered = values if presorted else np.sort(np.asarray(values, dtype='float64'))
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
    with ExitStack() as stack:
        ds = stack.enter_context(opened(blob,allow_large=True))
        mask = None
        if data.mask is not None:
            _, mask_blob, mask_parent = resolve_raster(store,data.mask)
            mask = stack.enter_context(opened(mask_blob,allow_large=True))
            if not same_grid(ds,mask): raise ValueError('共同有效区与来源网格不一致；请先统一栅格网格')
            sources.append(mask_parent)
        large = tiled.needs_windows(descriptor)
        if large:
            ordered = tiled.ordered_samples(store,ds,data.band,mask)
            breaks,sample_count = natural_breaks(ordered,data.classes,data.sample_size,presorted=True)
            minimum, n = float(ordered[0]), len(ordered)
            del ordered
            classes,valid = tiled.scratch(store,ds.shape,'uint8'),tiled.scratch(store,ds.shape,bool)
            groups = {}
            for win in tiled.windows(ds.width,ds.height):
                x,v = band_values(ds,data.band,window=win)
                if mask is not None:
                    v &= band_values(mask,1,window=win)[1]
                codes = np.searchsorted(breaks,x,side='left')+1
                classes[win.toslices()],valid[win.toslices()]=codes,v
                tiled.classify_area(groups,codes,v,win,ds.transform,ds.crs)
            counts=[groups[i].count for i in range(1,len(breaks)+1)]
        else:
            values,valid=band_values(ds,data.band)
            if mask is not None:
                valid &= band_values(mask,1)[1]
            breaks,sample_count=natural_breaks(values[valid],data.classes,data.sample_size)
            minimum,n=float(values[valid].min()),int(valid.sum())
            classes=np.searchsorted(breaks,values,side='left')+1
            counts=[int(np.sum(valid&(classes==i))) for i in range(1,len(breaks)+1)]
        rows=[]
        for index,upper in enumerate(breaks):
            if large:
                surface,method=groups[index+1].area,groups[index+1].method
            else:
                surface,method=area(valid & (classes == index+1), ds.transform, ds.crs)
            rows.append({'class': index+1, 'lower': minimum if index == 0 else breaks[index-1], 'upper': upper,
                         'count': counts[index], 'area_km2': surface/1e6 if surface is not None else None})
        report = {'columns': list(rows[0]), 'rows': rows, 'metadata': {'notes': '第一类包含最小值，其后为左开右闭区间；不跨越 NoData。样本由排序后的等频位置确定性选取。'}}
        metadata = {'operation': 'jenks', 'requested_classes': data.classes, 'effective_classes': len(breaks),
                    'breaks': breaks, 'class_counts': counts, 'valid_count': n, 'sample_count': sample_count,
                    'sample_policy': 'sorted equal-frequency positions including endpoints',
                    'interval_policy': 'upper-inclusive; first class includes minimum',
                    'mask_policy': 'source validity intersect optional mask first-band validity',
                    'sources': sources, 'calibrated_once': True, 'area_method': method, 'report': report}
        if large:
            return tiled.from_grid(store,ds,sources,'自然断点 / '+descriptor.name,'classification',metadata,classes,valid)
        result = generated(classes, valid, ds, descriptor, parent, ('自然断点 / '+descriptor.name)[:200], 'classification', metadata)
        # The mask is a real input, retained in both result and run provenance.
        from dataclasses import replace
        return replace(result, sources=sources)


def governance(data, store):
    descriptor, blob, parent = resolve_raster(store, data.source)
    with opened(blob,allow_large=True) as ds:
        rows, cols = governance_layout(ds.crs, ds.transform, ds.width, ds.height, data.cell_size)
        from rasterio.windows import Window
        total=0
        project = Transformer.from_crs(ds.crs, 'EPSG:4326', always_xy=True).transform
        pixel_area = abs(ds.transform.a * ds.transform.e)
        features, groups = [], {}
        for row in range(0, ds.height, rows):
            for col in range(0, ds.width, cols):
                win=Window(col,row,min(cols,ds.width-col),min(rows,ds.height-row))
                values,mask=band_values(ds,data.band,window=win)
                selected=values[mask]
                if np.any(selected != np.rint(selected)) or np.any(selected < 0) or np.any(selected > 65535):
                    raise ValueError('治理来源必须是 0–65535 的整数短板位编码；NoData 除外')
                codes=selected.astype('int64')
                total+=codes.size
                if not codes.size: continue
                unique, counts = np.unique(codes, return_counts=True)
                at = int(np.argmax(counts))
                dominant = int(unique[at]); category = dominant.bit_count()
                affine = ds.transform @ Affine.translation(col, row)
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
                    'origin': [ds.transform.c, ds.transform.f], 'valid_count': total, 'grid_count': len(features),
                    'valid_area_km2': total*pixel_area/1e6, 'calibrated_once': True,
                    'rule': 'dominant exact bit code; ties use smallest code; bit count after mode; geometry and area from valid pixels',
                    'report': {'columns': ['shortboard_count', 'grids', 'valid_km2'], 'rows': summary,
                               'metadata': {'notes': '先取精确位编码的众数，再统计其置位数；并列选择较小编码。边缘与空洞按实际有效像元计算面积。'}}}
        return checked_collection({'type': 'FeatureCollection', 'features': features, 'metadata': metadata}), [parent]


def otsu_threshold(values, bins=256):
    """Deterministic histogram Otsu threshold maximizing between-class variance."""
    v = np.asarray(values, dtype='float64')
    if not v.size:
        raise ValueError('输入栅格没有有效像元')
    lo, hi = float(v.min()), float(v.max())
    if not math.isfinite(lo) or not math.isfinite(hi) or hi <= lo:
        raise ValueError('输入栅格有效像元为常量，无法计算 Otsu 阈值')
    hist, edges = np.histogram(v, bins=bins)
    return otsu_histogram(hist,edges)


def otsu_histogram(hist,edges):
    hist = hist.astype('float64')
    prob = hist / hist.sum()
    centers = 0.5 * (edges[:-1] + edges[1:])
    w0 = np.cumsum(prob)[:-1]
    w1 = 1.0 - w0
    mu_t = float(np.sum(prob * centers))
    mu0_num = np.cumsum(prob * centers)[:-1]
    split_ok = (w0 > 1e-12) & (w1 > 1e-12)
    if not np.any(split_ok):
        raise ValueError('有效像元分布无法划分为两类')
    m0 = np.divide(mu0_num, w0, out=np.zeros_like(w0), where=split_ok)
    m1 = np.divide(mu_t - mu0_num, w1, out=np.zeros_like(w1), where=split_ok)
    between_var = np.where(split_ok, w0 * w1 * (m0 - m1) ** 2, -1.0)
    max_var = float(between_var.max())
    best = np.flatnonzero(split_ok & np.isclose(between_var, max_var, rtol=1e-12, atol=1e-15))
    threshold = float(np.mean(edges[best + 1]))
    return threshold, max_var


def otsu_handler(data, store):
    descriptor, blob, parent = resolve_raster(store, data.source)
    with opened(blob,allow_large=True) as ds:
        def domain_values(win):
            x,v=band_values(ds,data.band,window=win)
            if data.value_min is not None: v &= x>=data.value_min
            if data.value_max is not None: v &= x<=data.value_max
            return x[v]
        lo,hi=math.inf,-math.inf
        for win in tiled.windows(ds.width,ds.height):
            x=domain_values(win)
            if x.size:
                lo,hi=min(lo,float(x.min())),max(hi,float(x.max()))
        if lo==math.inf: raise ValueError('指定统计值域内没有有效像元')
        if hi<=lo: raise ValueError('输入栅格有效像元为常量，无法计算 Otsu 阈值')
        hist=np.zeros(data.bins,dtype='int64')
        for win in tiled.windows(ds.width,ds.height):
            counts,edges=np.histogram(domain_values(win),bins=data.bins,range=(lo,hi))
            hist+=counts
        threshold,variance=otsu_histogram(hist,edges)
        fg,all_cells=tiled.Coverage(),tiled.Coverage()
        large=tiled.needs_windows(descriptor)
        selected,valid=[tiled.scratch(store,ds.shape,bool) if large else np.empty(ds.shape,bool) for _ in range(2)]
        for win in tiled.windows(ds.width,ds.height):
            x,v=band_values(ds,data.band,window=win)
            take=v & ((x>=threshold) if data.direction=='above' else (x<=threshold))
            selected[win.toslices()],valid[win.toslices()]=take,v
            fg.add(take,ds,win)
            all_cells.add(v,ds,win)
        sel_area_m2,area_method,sel_count=fg.area,fg.method,fg.count
        val_area_m2,val_count=all_cells.area,all_cells.count
        sel_km2 = (sel_area_m2 / 1e6) if sel_area_m2 is not None else None
        val_km2 = (val_area_m2 / 1e6) if val_area_m2 is not None else None
        rows = [
            {'category': 1, 'label': '目标提取区 (1)', 'pixel_count': sel_count,
             'area_km2': sel_km2, 'share_pct': (100.0 * sel_count / val_count) if val_count else 0.0},
            {'category': 0, 'label': '背景非目标 (0)', 'pixel_count': val_count - sel_count,
             'area_km2': ((val_area_m2 - sel_area_m2) / 1e6) if (val_area_m2 is not None and sel_area_m2 is not None) else None,
             'share_pct': (100.0 * (val_count - sel_count) / val_count) if val_count else 0.0},
        ]
        metadata = {
            'operation': 'otsu', 'band': data.band, 'bins': data.bins, 'direction': data.direction,
            'value_min': data.value_min, 'value_max': data.value_max,
            'otsu_threshold': threshold, 'between_class_variance': variance,
            'selected_count': sel_count, 'valid_count': val_count,
            'selected_fraction': (sel_count / val_count) if val_count else 0.0,
            'area_m2': sel_area_m2, 'area_km2': sel_km2, 'valid_area_m2': val_area_m2, 'valid_area_km2': val_km2,
            'area_method': area_method, 'calibrated_once': True,
            'output_semantics': 'binary mask: 1 selected by Otsu threshold, 0 unselected within valid source pixels',
            'report': {'columns': ['category', 'label', 'pixel_count', 'area_km2', 'share_pct'], 'rows': rows,
                       'metadata': {'notes': f'Otsu 自适应阈值 = {threshold:.6f}（方向：{data.direction}），保留源有效掩膜与 NoData。'}},
        }
        if large:
            return tiled.from_grid(store,ds,parent,'Otsu二值提取 / '+descriptor.name,'mask',metadata,selected,valid)
        return generated(selected.astype('float32'), valid, ds, descriptor, parent,
                         ('Otsu二值提取 / ' + descriptor.name)[:200], 'mask', metadata)


def change_matrix_handler(data, store):
    with ExitStack() as stack:
        b_desc, b_blob, b_parent = resolve_raster(store, data.before)
        a_desc, a_blob, a_parent = resolve_raster(store, data.after)
        b_ds = stack.enter_context(opened(b_blob,allow_large=True))
        a_ds = stack.enter_context(opened(a_blob,allow_large=True))
        parents = [b_parent, a_parent]
        ref_desc = None
        if data.reference is not None:
            ref_desc, _, ref_parent = resolve_raster(store, data.reference)
            parents.append(ref_parent)
        target = target_grid(data.grid, ref_desc, b_ds)
        if data.grid is None and data.reference is None and not same_analysis_grid(grid_from(b_ds), grid_from(a_ds)):
            raise ValueError('两期栅格网格不一致，请先统一网格或指定参考栅格')
        from functools import partial
        def reader(ds,band):
            if same_analysis_grid(grid_from(ds),target):
                return partial(band_values,ds,band)
            return stack.enter_context(tiled.warped_band(store,ds,band,target,data.resampling,
                                                         data.minimum_valid_coverage,pad_average=True))
        before,after=reader(b_ds,data.before_band),reader(a_ds,data.after_band)
        large=target.width*target.height>tiled.MAX_PIXELS
        shape_=(target.height,target.width)
        def temp(dtype):
            return tiled.scratch(store,shape_,dtype) if large else np.empty(shape_,dtype)
        output,valid=temp('float32'),temp(bool)
        prev,post=set(),set()
        pairs={}
        area_method=None
        for win in tiled.windows(target.width,target.height):
            b,bv=before(window=win)
            a,av=after(window=win)
            common=bv & av
            valid[win.toslices()]=common
            if not common.any():
                output[win.toslices()]=0
                continue
            for values,labels in ((b,prev),(a,post)):
                codes=np.unique(values[common])
                if np.any(codes!=np.rint(codes)):
                    raise ValueError('变化检测矩阵要求两期输入为整数类别或 0/1 二值掩膜栅格')
                if np.any(np.abs(codes)>=2**53):
                    raise ValueError('类别编码超出可无损交换的整数范围，请先重分类')
                if len(codes)>16 or codes[0]<0 or len(labels.union(codes))>16:
                    raise ValueError('变化检测矩阵支持最多 16 个非负整数类别')
                labels.update(map(int,codes))
            # Store a compact, reversible pair index until the global codebook is known.
            bi,bidx=np.unique(b[common],return_inverse=True)
            ai,aidx=np.unique(a[common],return_inverse=True)
            compact=bidx*16+aidx
            tile=np.zeros(common.shape,dtype='uint16')
            tile[common]=compact
            codes={}
            tiled.classify_area(codes,tile,common,win,target.transform,target.crs)
            lut=np.zeros(256,dtype='uint16')
            for k,part in codes.items():
                pair=(int(bi[k//16]),int(ai[k%16]))
                if pair not in pairs:
                    pairs[pair]=(len(pairs),tiled.Coverage())
                seq,group=pairs[pair]
                group.count+=part.count
                area_method=part.method
                group.area=None if part.area is None else group.area+part.area
                lut[k]=seq
            output[win.toslices()]=lut[tile]
        if not pairs:raise ValueError('两期栅格在共同有效区内没有有效像元')
        b_classes,a_classes=sorted(prev),sorted(post)
        binary_mode=prev<={0,1} and post<={0,1}
        total_valid=sum(c.count for _,c in pairs.values())
        total_area_m2=sum(c.area or 0 for _,c in pairs.values())
        translate=np.zeros(len(pairs),dtype='float32')
        if area_method == 'area unavailable for this grid':
            raise ValueError('当前坐标系网格无法计算变化面积，请先统一至投影或 WGS84 网格')
        rows = []
        if binary_mode:
            labels = {
                0: (0, 0, '持续非水体 (0→0)'),
                1: (1, 0, '水域萎缩/退水 (1→0)'),
                2: (0, 1, '水域扩张/淹没 (0→1)'),
                3: (1, 1, '稳定/永久水体 (1→1)'),
            }
            code_areas = {}
            for code, (fc, tc, label) in labels.items():
                seq,part=pairs.get((fc,tc),(None,tiled.Coverage()))
                if seq is not None:translate[seq]=code
                cnt,pair_m2=part.count,part.area
                pair_km2 = pair_m2 / 1e6
                code_areas[code] = pair_km2
                rows.append({
                    'code': code, 'from_class': fc, 'to_class': tc, 'label': label,
                    'pixel_count': cnt, 'area_km2': pair_km2,
                    'share_pct': (100.0 * cnt / total_valid) if total_valid else 0.0,
                })
            before_water = code_areas[1] + code_areas[3]
            after_water = code_areas[2] + code_areas[3]
            net_change = after_water - before_water
            change_rate = (100.0 * net_change / before_water) if before_water > 0 else None
            summary_stats = {
                'binary_mode': True,
                'before_water_km2': before_water, 'after_water_km2': after_water,
                'stable_water_km2': code_areas[3], 'loss_km2': code_areas[1], 'gain_km2': code_areas[2],
                'persistent_nonwater_km2': code_areas[0],
                'net_change_km2': net_change, 'change_rate_pct': change_rate,
            }
        else:
            stride = max(10, max(a_classes) + 1)
            # Evaluate in Python integers before any fixed-width multiplication.
            dense = max(b_classes) * stride + max(a_classes) > 2**24
            summary_stats = {'binary_mode': False, 'encoding': 'dense' if dense else 'stride', 'codebook': []}
            if not dense:
                summary_stats['code_stride'] = stride
            for fc in b_classes:
                for tc in a_classes:
                    if (fc,tc) not in pairs:continue
                    seq,part=pairs[fc,tc]
                    cnt=part.count
                    index = len(rows)
                    code = index + 1 if dense else fc * stride + tc
                    translate[seq] = code
                    rgb = (QUALITATIVE_RGB[index] if index < len(QUALITATIVE_RGB) else
                           tuple(round(v * 255) for v in colorsys.hsv_to_rgb((index * .61803399) % 1, .67, .78)))
                    summary_stats['codebook'].append(dict(code=code, from_class=fc, to_class=tc,
                                                          color='#%02x%02x%02x' % rgb))
                    pair_m2 = part.area
                    rows.append({
                        'code': code, 'from_class': fc, 'to_class': tc, 'label': f'{fc}→{tc}',
                        'pixel_count': cnt, 'area_km2': pair_m2 / 1e6,
                        'share_pct': (100.0 * cnt / total_valid) if total_valid else 0.0,
                    })
        metadata = {
            'operation': 'change_matrix',
            'before_band': data.before_band, 'after_band': data.after_band,
            'resampling': data.resampling, 'grid': target.metadata(),
            'valid_count': total_valid, 'common_area_km2': total_area_m2 / 1e6,
            'area_method': area_method, 'calibrated_once': True,
            'before_classes': b_classes, 'after_classes': a_classes,
            **summary_stats,
            'report': {'columns': ['code', 'from_class', 'to_class', 'label', 'pixel_count', 'area_km2', 'share_pct'],
                       'rows': rows, 'metadata': {'notes': '在两期共同有效像元上统计面积转移矩阵，保持面积守恒。'}},
        }
        name = f'变化转移 / {b_desc.name} → {a_desc.name}'[:200]
        for win in tiled.windows(target.width,target.height):
            sl=win.toslices()
            output[sl]=translate[output[sl].astype('uint8')]
        if large:
            return tiled.from_grid(store,target,parents,name,'classification',metadata,output,valid)
        blob = encode(output, valid, target.transform, target.crs, [name], tags=analysis_tags(metadata))
        descriptor = describe(blob, name, 'classification', {'parents': parents, 'operation': metadata})
        return StagedResult({'type': 'RasterResult', 'raster': descriptor.model_dump(mode='json'), 'metadata': metadata}, parents, (descriptor, blob))


def preflight(operation, data, sources):
    if operation == 'otsu':
        descriptor = sources['source'].descriptor
        if data.band > descriptor.count:
            raise ValueError('波段编号超出来源范围')
        first = descriptor.bands[0].model_copy(update={'index': 1, 'scale': 1., 'offset': 0., 'dtype': 'float32', 'minimum': 0., 'maximum': 1., 'nodata': None, 'nodata_is_nan': True})
        return SourceState(descriptor.model_copy(update={'count': 1, 'bands': [first], 'role': 'mask'}), fields_known=False)
    if operation == 'change_matrix':
        before_desc = sources['before'].descriptor
        after_desc = sources['after'].descriptor
        if data.before_band > before_desc.count or data.after_band > after_desc.count:
            raise ValueError('波段编号超出来源范围')
        ref_desc = sources['reference'].descriptor if data.reference else None
        target = target_grid(data.grid, ref_desc, before_desc)
        if data.grid is None and ref_desc is None and not same_analysis_grid(grid_from(before_desc), grid_from(after_desc)):
            raise ValueError('两期栅格网格不一致，请先统一网格或指定参考栅格')
        band = before_desc.bands[0].model_copy(update={'index': 1, 'scale': 1., 'offset': 0., 'dtype': 'float32', 'nodata': None, 'nodata_is_nan': True, 'minimum': None, 'maximum': None, 'mean': None})
        corners = [target.transform * pt for pt in [(0, 0), (target.width, 0), (target.width, target.height), (0, target.height)]]
        bounds = (min(x for x, _ in corners), min(y for _, y in corners), max(x for x, _ in corners), max(y for _, y in corners))
        return SourceState(before_desc.model_copy(update={'crs': target.metadata()['crs'], 'transform': target.metadata()['transform'], 'width': target.width, 'height': target.height, 'bounds': bounds, 'count': 1, 'bands': [band], 'role': 'classification'}), fields_known=False)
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
    return SourceState(descriptor.model_copy(update={'count': 1, 'bands': [first], 'role': 'classification'}), fields_known=False)


def definitions():
    result = []
    for operation, name, model, handler, description in [
        ('jenks', '自然断点分级', Jenks, jenks, '确定性 Fisher–Jenks 自然断点；输出分类栅格、分界、像元数量和面积报告，可限定共同有效区。'),
        ('governance_grid', '治理单元统计', Governance, governance, '将整数短板位编码聚合到较粗网格，统计主导编码、短板数与实际有效面积，并输出分组报告。'),
        ('otsu', 'Otsu 自适应阈值二值化', Otsu, otsu_handler, '基于有效像元直方图最大化类间方差求取 Otsu 最优阈值，输出 0/1 掩膜、阈值及面积报告。'),
        ('change_matrix', '双期变化转移矩阵', ChangeMatrix, change_matrix_handler, '在两期整数分类或水体掩膜共同有效区上计算变化格局栅格与面积转移矩阵（二值输入编码：0非水体/1萎缩/2扩张/3稳定）。'),
    ]:
        vector = operation == 'governance_grid'
        spec = GeoToolSpec(id='raster.'+operation, name=name, description=description, input_schema=model.model_json_schema(), version='1.0.1' if operation in ('change_matrix','otsu','jenks') else '1.0.0',
                           output_kind='FeatureCollection' if vector else 'RasterResult', output_media_type='application/geo+json' if vector else 'application/json')
        slots = ('source',) if operation in ('governance_grid', 'otsu') else ('before', 'after', 'reference') if operation == 'change_matrix' else ('source', 'mask')
        result.append(Registration(spec, model, handler, slots, partial(preflight, operation), reference_types={key: 'raster' for key in slots},
                                   eligibility_context=lambda context: context.get('raster') is not None))
    return result
