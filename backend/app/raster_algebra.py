"""Resource-bound multi-raster algebra and exact grid alignment."""
from contextlib import ExitStack
import keyword
import re

import numpy as np
from pydantic import Field, model_validator

from .schemas import StrictModel
from .resource_models import RasterRef
from .raster_grid import RasterGrid, ResamplingMethod, target_grid, grid_from, same_grid, aligned_band, class_preserving_resampling, check_discrete_output
from . import windowed_rasters as tiled
from .raster_core import opened, band_values, MAX_PIXELS, MAX_CELLS, encode, describe, stats
from .registry import StagedResult, SourceState, resolve_raster


class NamedRaster(RasterRef):
    alias: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_]{0,31}$', description='公式中的变量名，例如 company、P；区分大小写。')
    band: int = Field(default=1, ge=1, le=16, strict=True)


class GridInput(StrictModel):
    grid: RasterGrid | None = None
    reference: RasterRef | None = Field(default=None, description='复用此栅格的 CRS、原点、行列数和像元大小；与自定义网格二选一。', json_schema_extra={'x-geospace-label':'参考栅格'})
    resampling: ResamplingMethod = 'nearest'
    minimum_valid_coverage: float = Field(default=0, ge=0, le=1, strict=True, allow_inf_nan=False,
        description='面积平均时要求的有效源覆盖比例，0 表示只要存在有效贡献；例如 0.5。')

    @model_validator(mode='after')
    def one_grid(self):
        if self.grid is not None and self.reference is not None:
            raise ValueError('目标网格与参考栅格只能选择一种')
        if self.minimum_valid_coverage > 0 and self.resampling != 'average':
            raise ValueError('有效源覆盖比例仅用于面积平均重采样')
        return self


class Align(GridInput):
    source: RasterRef
    band: int = Field(default=1, ge=1, le=16, strict=True)
    resampling: ResamplingMethod = 'average'

    @model_validator(mode='after')
    def explicit_grid(self):
        if self.grid is None and self.reference is None:
            raise ValueError('统一网格需要填写目标网格或选择参考栅格')
        return self


class Calculator(GridInput):
    source: RasterRef | None = None
    rasters: list[NamedRaster] = Field(default_factory=list, max_length=8)
    expression: str = Field(min_length=1, max_length=2000, description='单影像用 B1/B2；多图层用命名变量，例如 (company+tourism+foodhotel)/3。')

    @model_validator(mode='after')
    def inputs(self):
        from .basic_rasters import FUNCTIONS
        if bool(self.source) == bool(self.rasters):
            raise ValueError('请选择单影像或多图层输入，不能同时使用或都不填写')
        aliases = [r.alias for r in self.rasters]
        if len(set(aliases)) != len(aliases):
            raise ValueError('图层变量名不能重复')
        if any(alias in FUNCTIONS or keyword.iskeyword(alias) or re.fullmatch(r'B\d+', alias) for alias in aliases):
            raise ValueError('变量名不能使用函数名、保留字或 B 加波段编号')
        return self


def expression_inputs(data, descriptors):
    from .basic_rasters import parse_expression
    if data.source is not None:
        descriptor = descriptors['source']
        tree, bands = parse_expression(data.expression, descriptor.count)
        return tree, [('B'+str(band), 'source', band) for band in sorted(bands)]
    variables = {r.alias for r in data.rasters}
    tree, used = parse_expression(data.expression, variables)
    if used != variables:
        raise ValueError('请移除公式未使用的图层变量：'+', '.join(sorted(variables-used)))
    result = []
    for i, raster in enumerate(data.rasters):
        if raster.band > descriptors['rasters'][i].count:
            raise ValueError(raster.alias+'：波段编号超出来源范围')
        result.append((raster.alias, i, raster.band))
    return tree, result


def output(values, valid, target, parents, name, operation, role=None):
    check_discrete_output(values, valid, role)
    representable = np.isfinite(values) & (np.abs(values) <= np.finfo('float32').max)
    metadata = {**operation, 'invalid_result_count': int((valid & ~representable).sum()),
                'grid': target.metadata(), 'calibrated_once': True, 'output_dtype': 'float32'}
    valid = valid & representable
    metadata.update(stats(values, valid))
    blob = encode(values, valid, target.transform, target.crs, [name])
    descriptor = describe(blob, name[:200], role or 'generic', {'parents': parents, 'operation': metadata})
    return StagedResult({'type': 'RasterResult', 'raster': descriptor.model_dump(mode='json'), 'metadata': metadata}, parents, (descriptor, blob))


def windowed_algebra(store, rasters, parents, target, bindings, name, metadata, *, tree=None, role=None):
    from .basic_rasters import evaluate
    from functools import partial
    metadata.update(grid=target.metadata(), calibrated_once=True, output_dtype='float32', invalid_result_count=0)
    with ExitStack() as stack:
        readers = {}
        for alias,key,band in bindings:
            ds = rasters[key]
            if same_grid(grid_from(ds),target):
                readers[alias] = partial(band_values,ds,band)
            else:
                readers[alias] = stack.enter_context(tiled.warped_band(
                    store,ds,band,target,metadata['resampling'],metadata['minimum_valid_coverage'],pad_average=True))

        def blocks():
            for win in tiled.windows(target.width,target.height):
                arrays = {}
                valid = np.ones((win.height,win.width),dtype=bool)
                for alias,reader in readers.items():
                    arrays[alias],mask = reader(window=win)
                    valid &= mask
                values = arrays['source'] if tree is None else np.broadcast_to(
                    evaluate(tree,arrays),valid.shape).astype('float64')
                check_discrete_output(values,valid,role)
                good = np.isfinite(values) & (np.abs(values)<=np.finfo('float32').max)
                metadata['invalid_result_count'] += int((valid & ~good).sum())
                yield win,values,valid & good
        return tiled.output(store,name,role or 'generic',parents,metadata,target.width,target.height,
                            target.transform,target.crs,blocks(),include_stats=True)


def execute(operation, data, store):
    from .basic_rasters import evaluate
    refs = [('source', data.source)] if data.source else [(i, r) for i, r in enumerate(data.rasters)]
    with ExitStack() as stack:
        large = False
        rasters = {}; parents = []; descriptors = {'rasters': []}
        for key, ref in refs:
            descriptor, blob, parent = resolve_raster(store, ref)
            large |= tiled.needs_windows(descriptor)
            rasters[key] = stack.enter_context(opened(blob,allow_large=True)); parents.append(parent)
            if key == 'source': descriptors['source'] = descriptor
            else: descriptors['rasters'].append(descriptor)
        reference = None
        if data.reference is not None:
            descriptor, _, parent = resolve_raster(store, data.reference)
            reference = descriptor; parents.append(parent)
        target = target_grid(data.grid, reference, next(iter(rasters.values())))
        large |= target.width*target.height>MAX_PIXELS
        if operation == 'align':
            method, role = class_preserving_resampling(descriptors['source'], data)
            if large:
                return windowed_algebra(store,rasters,parents,target,[('source','source',data.band)],
                    '统一网格 / '+descriptors['source'].name,
                    {'operation':'align','resampling':method,'source_band':data.band,
                     'minimum_valid_coverage':data.minimum_valid_coverage,
                     'mask_policy':'valid source values; outside coverage is NoData'},role=role)
            values, valid = aligned_band(rasters['source'], data.band, target, method, data.minimum_valid_coverage)
            return output(values, valid, target, parents, '统一网格 / '+descriptors['source'].name,
                          {'operation': 'align', 'resampling': method, 'source_band': data.band, 'minimum_valid_coverage': data.minimum_valid_coverage,
                           'mask_policy': 'valid source values; outside coverage is NoData'}, role=role)
        tree, bindings = expression_inputs(data, descriptors)
        if data.grid is None and data.reference is None and any(not same_grid(grid_from(ds), target) for ds in rasters.values()):
            raise ValueError('输入栅格网格不一致，请明确选择目标网格或参考栅格及重采样方法')
        if large or target.width*target.height*len(bindings)>MAX_CELLS:
            return windowed_algebra(store,rasters,parents,target,bindings,'栅格计算结果',
                {'operation':'calculator','expression':data.expression,'variables':[alias for alias,_,_ in bindings],
                 'resampling':data.resampling,'minimum_valid_coverage':data.minimum_valid_coverage,
                 'mask_policy':'intersection of referenced bands; finite result'},tree=tree)
        arrays = {}; valid = np.ones((target.height, target.width), dtype=bool)
        for alias, key, band in bindings:
            values, mask = aligned_band(rasters[key], band, target, data.resampling, data.minimum_valid_coverage)
            arrays[alias] = values; valid &= mask
        values = np.broadcast_to(evaluate(tree, arrays), valid.shape).astype('float64')
        return output(values, valid, target, parents, '栅格计算结果', {'operation': 'calculator', 'expression': data.expression,
                      'variables': [alias for alias, _, _ in bindings], 'resampling': data.resampling, 'minimum_valid_coverage': data.minimum_valid_coverage,
                      'mask_policy': 'intersection of referenced bands; finite result'})


def preflight(operation, data, sources):
    descriptors = {'rasters': [s.descriptor for s in sources.get('rasters', [])]}
    if data.source: descriptors['source'] = sources['source'].descriptor
    first = descriptors.get('source') or descriptors['rasters'][0]
    reference = sources['reference'].descriptor if data.reference else None
    target = target_grid(data.grid, reference, first)
    role = None
    if operation == 'align':
        if data.band > first.count: raise ValueError('波段编号超出来源范围')
        _, role = class_preserving_resampling(first, data)
    else:
        _, bindings = expression_inputs(data, descriptors)
        if data.grid is None and reference is None and any(not same_grid(grid_from(d), target) for d in descriptors['rasters']):
            raise ValueError('输入栅格网格不一致，请明确选择目标网格或参考栅格及重采样方法')
    band = first.bands[data.band - 1 if operation == 'align' else 0].model_copy(update={'index': 1, 'scale': 1.0, 'offset': 0.0, 'dtype': 'float32', 'nodata': None,
                                         'nodata_is_nan': True, 'minimum': None, 'maximum': None, 'mean': None})
    corners = [target.transform @ point for point in [(0, 0), (target.width, 0), (0, target.height), (target.width, target.height)]]
    bounds = (min(x for x, _ in corners), min(y for _, y in corners), max(x for x, _ in corners), max(y for _, y in corners))
    return SourceState(first.model_copy(update={'crs': target.metadata()['crs'], 'transform': target.metadata()['transform'],
                       'width': target.width, 'height': target.height, 'bounds': bounds, 'count': 1, 'bands': [band], 'role': role or 'generic',
                       'provenance': {} if operation == 'align' else first.provenance}), fields_known=False)
