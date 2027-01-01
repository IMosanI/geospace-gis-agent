"""Explicit normalization domains and normalized weighted raster evaluation."""
from contextlib import ExitStack
from typing import Literal
import numpy as np
from pydantic import Field, model_validator
from .schemas import StrictModel, GeoToolSpec
from .resource_models import RasterRef
from .raster_algebra import GridInput, NamedRaster, Calculator, output, preflight as algebra_preflight
from .raster_grid import grid_from, same_grid, target_grid, aligned_band
from .raster_core import opened, band_values
from . import windowed_rasters as tiled
from .registry import Registration, resolve_raster


class Normalize(StrictModel):
    source: RasterRef
    band: int = Field(default=1, ge=1, le=16, strict=True)
    mask: RasterRef | None = Field(default=None, description='共同有效区；只读取掩膜有效性，零值有效，网格必须相同。')
    direction: Literal['positive','negative'] = Field(default='positive', description='正向：(x-min)/(max-min)；反向：(max-x)/(max-min)。')
    constant_policy: Literal['zero','error'] = Field(default='zero', description='统计域全部相同时：输出零或报错；零表示无区分信息。')


class WeightedRaster(NamedRaster):
    weight: float = Field(default=1, ge=0, strict=True, allow_inf_nan=False)


class Weighted(GridInput):
    rasters: list[WeightedRaster] = Field(min_length=1, max_length=8)

    @model_validator(mode='after')
    def valid_weights(self):
        if not np.isfinite(sum(r.weight for r in self.rasters)) or sum(r.weight for r in self.rasters) <= 0:
            raise ValueError('权重总和必须为有限正数')
        aliases = [r.alias for r in self.rasters]
        if len(set(aliases)) != len(aliases): raise ValueError('指标名称不能重复')
        return self


def calculator(data):
    active = [r for r in data.rasters if r.weight > 0]
    total = sum(r.weight for r in active)
    return Calculator(rasters=[{k:v for k,v in r.model_dump().items() if k != 'weight'} for r in active],
        expression='+'.join(f'{r.alias}*{r.weight/total!r}' for r in active),
        **data.model_dump(include={'grid','reference','resampling','minimum_valid_coverage'}))


def execute_normalize(data, store):
    descriptor, blob, parent = resolve_raster(store, data.source)
    parents = [parent]
    with ExitStack() as stack:
        ds=stack.enter_context(opened(blob,allow_large=True))
        grid=grid_from(ds)
        mask_ds=None
        if data.mask:
            _, mask_blob, mask_parent = resolve_raster(store, data.mask)
            parents.append(mask_parent)
            mask_ds=stack.enter_context(opened(mask_blob,allow_large=True))
            if not same_grid(grid_from(mask_ds), grid): raise ValueError('共同有效区与来源网格不一致，请先统一栅格网格')
        def read(win):
            x,v=band_values(ds,data.band,window=win)
            if mask_ds is not None:
                v &= band_values(mask_ds,1,window=win)[1]
            return x,v
        if tiled.needs_windows(descriptor):
            totals=tiled.Moments()
            for win in tiled.windows(ds.width,ds.height):
                totals.add(*read(win))
            if not totals.n:raise ValueError('统计域没有有效像元')
            low,high=totals.minimum,totals.maximum
            if low==high and data.constant_policy=='error':raise ValueError('统计域为常量，无法极差标准化')
            def blocks():
                for win in tiled.windows(ds.width,ds.height):
                    x,v=read(win)
                    y=np.zeros_like(x) if low==high else ((x-low) if data.direction=='positive' else (high-x))/(high-low)
                    yield win,y,v
            meta=dict(operation='normalize',direction=data.direction,source_minimum=low,source_maximum=high,
                      constant_policy=data.constant_policy,constant_domain=low==high,mask_policy='source and optional common mask',
                      invalid_result_count=0,grid=grid.metadata(),calibrated_once=True,output_dtype='float32')
            return tiled.output(store,'标准化 / '+descriptor.name,'generic',parents,meta,ds.width,ds.height,
                                ds.transform,ds.crs,blocks(),include_stats=True)
        values,valid=read(None)
        if not valid.any(): raise ValueError('统计域没有有效像元')
        low, high = float(values[valid].min()), float(values[valid].max())
        if low == high:
            if data.constant_policy == 'error': raise ValueError('统计域为常量，无法极差标准化')
            result = np.zeros_like(values)
        else:
            result = (values-low)/(high-low) if data.direction == 'positive' else (high-values)/(high-low)
        return output(result, valid, grid, parents, '标准化 / '+descriptor.name,
            {'operation':'normalize','direction':data.direction,'source_minimum':low,'source_maximum':high,
             'constant_policy':data.constant_policy,'constant_domain':low == high,'mask_policy':'source and optional common mask'})


def normalize_preflight(data, sources):
    source = sources['source'].descriptor
    if data.band > source.count: raise ValueError('波段编号超出来源范围')
    if data.mask and not same_grid(grid_from(source), grid_from(sources['mask'].descriptor)):
        raise ValueError('共同有效区网格不一致，请先统一网格')
    return algebra_preflight('calculator',Calculator(source=data.source,expression='B'+str(data.band)),{'source':sources['source']})


def execute_weighted(data, store):
    from .raster_algebra import execute
    result = execute('calculator', calculator(data), store)
    total = sum(r.weight for r in data.rasters)
    metadata = result.artifact['metadata']
    metadata.update(operation='weighted_mean',weights=[{'alias':r.alias,'weight':r.weight,'normalized_weight':r.weight/total} for r in data.rasters],
                    zero_weight_policy='excluded from calculation and common mask')
    # Retain even zero-weight inputs as declared, versioned provenance.
    for r in data.rasters:
        if r.weight == 0:
            _, _, parent = resolve_raster(store, r); result.sources.append(parent)
    result.raster[0].provenance['operation'].update(metadata)
    result.raster[0].provenance['parents'] = result.sources
    result.artifact['raster'] = result.raster[0].model_dump(mode='json')
    return result


def weighted_preflight(data, sources):
    active = [state for r,state in zip(data.rasters,sources['rasters']) if r.weight > 0]
    return algebra_preflight('calculator',calculator(data),{**sources,'rasters':active})


def definitions():
    result=[]
    for id,name,description,model,handler,preflight,slots,lists in [
        ('normalize','极差标准化','在来源或共同有效区内计算正向、反向 0–1 指标，明确处理常量。',Normalize,execute_normalize,normalize_preflight,('source','mask'),()),
        ('weighted_mean','多指标加权评价','按非负权重归一化求加权均值，使用正权重指标共同有效区。',Weighted,execute_weighted,weighted_preflight,('reference',),('rasters',)),
    ]:
        spec=GeoToolSpec(id='raster.'+id,name=name,description=description,input_schema=model.model_json_schema(),version='1.0.0',output_kind='RasterResult',output_media_type='application/json')
        result.append(Registration(spec,model,handler,slots,preflight,reference_types={slot:'raster' for slot in (*slots,*lists)},reference_lists=lists,
            eligibility_context=lambda context:context.get('raster') is not None))
    return result
