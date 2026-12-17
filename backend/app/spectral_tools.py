"""Normalized spectral indices with named band roles and calibrated masks."""
from typing import Literal
import numpy as np
from pydantic import Field, model_validator, field_validator
from .resource_models import RasterRef
from .schemas import StrictModel, GeoToolSpec, GeoModuleSpec
from .registry import Registration, SourceState
from .modules import ModuleDefinition
from .raster_tools import get, generated, index_warnings
from .raster_core import opened, band_values, stats

class IndexInput(StrictModel):
    source: RasterRef
    index: Literal['NDVI','NDWI','MNDWI','NDBI']
    band_a: int = Field(ge=1,le=16,strict=True)
    band_b: int = Field(ge=1,le=16,strict=True)
    negative_reflectance: Literal['mask','allow_clipped'] = Field(default='mask', title='负反射率处理')

    @field_validator('index',mode='before')
    @classmethod
    def uppercase(cls,value):
        return value.strip().upper() if isinstance(value,str) else value

    @model_validator(mode='after')
    def distinct(self):
        if self.band_a == self.band_b: raise ValueError('spectral index requires distinct bands')
        return self

ROLES = {'NDVI':('NIR','red'),'NDWI':('green','NIR'),'MNDWI':('green','SWIR1'),'NDBI':('SWIR','NIR')}


def handler(data,store):
    descriptor,blob,source = get(data,store)
    with opened(blob) as ds:
        a,av = band_values(ds,data.band_a)
        b,bv = band_values(ds,data.band_b)
        valid = av&bv&np.isfinite(a+b)&(np.abs(a+b)>1e-12)
        negative = (a<0)|(b<0)
        if data.negative_reflectance == 'mask': valid &= ~negative
        output = np.zeros(a.shape,dtype='float64')
        np.divide(a-b,a+b,out=output,where=valid)
        valid &= np.isfinite(output)
        clipped = valid&((output < -1)|(output > 1))
        output = np.clip(output,-1,1)
        roles = ROLES[data.index]
        metadata = {'index':data.index,'formula':'(A-B)/(A+B)','band_a':data.band_a,'band_b':data.band_b,'band_a_role':roles[0],'band_b_role':roles[1],
                    'negative_reflectance':data.negative_reflectance,'negative_pixel_count':int((negative&av&bv).sum()),'clipped_count':int(clipped.sum()),'excluded_count':int(valid.size-valid.sum()),
                    'calibrated_once':True,'calibration':{'a_scale':ds.scales[data.band_a-1],'a_offset':ds.offsets[data.band_a-1],'b_scale':ds.scales[data.band_b-1],'b_offset':ds.offsets[data.band_b-1]},
                    'mask_policy':'both source masks; finite calibrated values; nonzero denominator; explicit negative-reflectance policy',**stats(output,valid)}
        metadata['warnings'] = index_warnings(valid, a, b, av & bv, metadata['calibration'])
        return generated(output,valid,ds,descriptor,source,data.index+' / '+descriptor.name,data.index.lower(),metadata)


def preflight(data,sources):
    descriptor = sources['source'].descriptor
    if max(data.band_a,data.band_b) > descriptor.count: raise ValueError('spectral band index exceeds source')
    first = descriptor.bands[data.band_a-1].model_copy(update={'dtype':'float32','unit':None,'index':1,'scale':1.0,'offset':0.0,'minimum':None,'maximum':None,'mean':None,'nodata':None,'nodata_is_nan':True})
    return SourceState(descriptor.model_copy(update={'count':1,'bands':[first],'role':data.index.lower()}),fields_known=False)


def module_definition():
    spec = GeoToolSpec(id='raster.index',name='NDVI NDWI MNDWI NDBI spectral index',description='Normalized index (A-B)/(A+B): NDVI=NIR/red, NDWI=green/NIR (McFeeters), MNDWI=green/SWIR1 (Xu 2006), NDBI=SWIR/NIR. Verify spectral band roles before execution.',version='1.0.0',input_schema=IndexInput.model_json_schema(),output_kind='RasterResult',output_media_type='application/json')
    item = Registration(spec,IndexInput,handler,('source',),preflight,reference_types={'source':'raster'},eligibility_context=lambda context: context.get('raster') is not None and context['raster'].count>=2)
    from .imagery_tools import definitions
    registrations = (item, *definitions())
    return ModuleDefinition(GeoModuleSpec(id='spectral.analysis',name='Remote sensing imagery',version='1.2.0',
        description='Band processing, spectral indices, PCA, contrast enhancement, classification and smoothing',
        tool_ids=[tool.spec.id for tool in registrations]), registrations)
