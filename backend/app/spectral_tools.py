"""Normalized spectral indices with named band roles and calibrated masks."""
from typing import Literal
import numpy as np
from pydantic import Field, model_validator, field_validator
from .resource_models import RasterRef
from .schemas import StrictModel, GeoToolSpec, GeoModuleSpec
from .registry import Registration, SourceState
from .modules import ModuleDefinition
from .raster_tools import get, generated, index_warnings
from .band_roles import PATTERNS, role_from_name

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


# Keep legacy band_a_role/band_b_role as the formula's required roles;
# the source roles below are independently inferred from named metadata.
BAND_DIAGNOSTIC_KEYS = (
    'band_a_expected_role', 'band_b_expected_role', 'band_a_actual_role',
    'band_b_actual_role', 'band_role_warning',
)


def index_band_diagnostics(data, descriptor):
    spectral = descriptor.provenance.get('spectral') or {}
    if not isinstance(spectral, dict):
        spectral = {}
    assumptions = spectral.get('roles')
    if not isinstance(assumptions, dict):
        assumptions = {}
    known = {i: role for role, i in assumptions.items()
             if type(i) is int and i > 0 and (role in PATTERNS or role in ('alpha', 'palette'))}
    sensor = spectral.get('sensor')
    sensor = sensor if isinstance(sensor, str) else None
    actual = []
    for i in (data.band_a, data.band_b):
        # Named sensor codes/roles are more specific than TIFF display color.
        actual.append(role_from_name(descriptor.bands[i - 1].name, sensor) or known.get(i))
    if not any(actual):
        return {}
    expected = ROLES[data.index]
    details = dict(zip(BAND_DIAGNOSTIC_KEYS, (*expected, *actual)))
    mismatches = []
    for i, want, found in zip((data.band_a, data.band_b), expected, actual):
        allowed = {'swir1', 'swir2'} if want == 'SWIR' else {want.lower()}
        if found and found not in allowed:
            mismatches.append(f'{i}号波段需要 {want}，检测到 {found}')
    if mismatches:
        details['band_role_warning'] = f'{data.index} 波段角色不匹配：' + '；'.join(mismatches) + '。请核对波段顺序。'
    return details


def index_band_warnings(data, descriptor):
    """Keep unknown metadata distinct from evidence of a wrong band order."""
    details = index_band_diagnostics(data, descriptor) if descriptor is not None else {}
    expected = ROLES[data.index]
    warnings = []
    mismatch = details.pop('band_role_warning', None)
    if mismatch:
        warnings.append({'code': 'spectral_band_role_mismatch', 'message': mismatch, **details})
    unknown = [
        f'{number} 号波段（需要 {role}）'
        for slot, number, role in zip(('a', 'b'), (data.band_a, data.band_b), expected)
        if not details.get(f'band_{slot}_actual_role')
    ]
    if unknown:
        warnings.append({
            'code': 'spectral_band_role_unknown',
            'message': f'{data.index} 无法确认' + '、'.join(unknown) + '的光谱角色，请对照影像说明核对。',
            'band_a_expected_role': expected[0], 'band_b_expected_role': expected[1],
            'band_a_actual_role': None, 'band_b_actual_role': None, **details,
        })
    return warnings


def handler(data,store):
    from .raster_tools import spectral
    return spectral(data,store)


def preflight(data,sources):
    source = sources['source']
    descriptor = source.descriptor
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
