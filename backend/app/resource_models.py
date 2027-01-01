"""Raster resources are distinct from vector datasets and STAC footprints."""
from datetime import datetime
from typing import Literal
from pydantic import Field, field_validator, model_validator
from .schemas import StrictModel, DataRef
from .json_values import finite_web_number

class RasterRef(DataRef):
    kind: Literal['raster', 'artifact']

class RasterBand(StrictModel):
    index: int
    name: str
    dtype: str
    nodata: float | None
    nodata_is_nan: bool = False
    scale: float
    offset: float
    unit: str | None = None
    valid_count: int
    minimum: float | None
    maximum: float | None
    mean: float | None

class RasterDescriptor(StrictModel):
    id: str
    name: str
    version: str
    created_at: datetime
    width: int
    height: int
    count: int
    crs: str
    transform: list[float]
    bounds: tuple[float, float, float, float]
    byte_size: int
    bands: list[RasterBand]
    role: str = 'generic'
    provenance: dict = Field(default_factory=dict)

    @model_validator(mode='after')
    def upgrade_managed_capabilities(self):
        # Previous descriptors used one flag for both whole-array conversion and analysis.
        p = self.provenance
        if (p.get('storage') in {'managed_original_tiff','managed_projected_tiff','managed_derived_tiff'}
                and p.get('full_resolution_analysis_supported') is False):
            self.provenance = {**p, 'full_resolution_analysis_supported': True,
                               'full_array_conversion_supported': False}
        return self


class RasterInput(StrictModel):
    source: RasterRef
    band: int = Field(default=1, ge=1, le=16, strict=True)

class NdviInput(StrictModel):
    source: RasterRef
    red_band: int = Field(default=1, ge=1, le=16, strict=True)
    nir_band: int = Field(default=2, ge=1, le=16, strict=True)
    quality_band: int | None = Field(default=None, ge=1, le=16, strict=True)
    quality_values: list[int] = Field(default_factory=lambda:[4,5,6], max_length=32)
    red_scale: float | None = None
    red_offset: float | None = None
    nir_scale: float | None = None
    nir_offset: float | None = None
    @field_validator('red_scale','red_offset','nir_scale','nir_offset', mode='before')
    @classmethod
    def numeric(cls,v):
        if v is not None and not finite_web_number(v): raise ValueError('calibration must be finite numeric values')
        return v
    @field_validator('quality_values',mode='before')
    @classmethod
    def quality(cls,v):
        if not isinstance(v,list) or any(type(x) is not int or not 0<=x<=255 for x in v): raise ValueError('quality values must be integer classes')
        return v
    @model_validator(mode='after')
    def distinct(self):
        if self.red_band==self.nir_band or self.quality_band in {self.red_band,self.nir_band}: raise ValueError('red, NIR and quality must be distinct bands')
        if self.quality_band is not None and not self.quality_values: raise ValueError('quality classes are required')
        if any(x is not None and x<=0 for x in [self.red_scale,self.nir_scale]): raise ValueError('reflectance scales must be positive')
        return self

class ThresholdInput(RasterInput):
    minimum: float
    maximum: float
    @field_validator('minimum','maximum',mode='before')
    @classmethod
    def numeric(cls,v):
        if not finite_web_number(v): raise ValueError('thresholds must be finite numbers')
        return v
    @model_validator(mode='after')
    def ordered(self):
        if self.minimum>self.maximum: raise ValueError('minimum must not exceed maximum')
        return self

class ClipInput(RasterInput):
    bbox: tuple[float,float,float,float]
    @field_validator('bbox',mode='before')
    @classmethod
    def bbox_numeric(cls,v):
        if not isinstance(v,(list,tuple)) or len(v)!=4 or any(not finite_web_number(x) for x in v): raise ValueError('bbox must contain finite numbers')
        return v
    @model_validator(mode='after')
    def extent(self):
        w,s,e,n=self.bbox
        if not -180<=w<e<=180 or not -85<=s<n<=85: raise ValueError('bbox must be WGS84 west,south,east,north')
        return self

class PointsInput(ThresholdInput):
    max_features: int = Field(default=1000,ge=1,le=2000,strict=True)

class ReprojectInput(RasterInput):
    target_crs: str = Field(min_length=1,max_length=32)
    @field_validator('target_crs')
    @classmethod
    def target(cls,v):
        import re
        if not re.fullmatch(r'EPSG:[0-9]{4,6}',v): raise ValueError('target CRS must be an EPSG code')
        return v

class InsarInput(RasterInput):
    quantity: Literal['velocity','displacement']
    unit: Literal['mm/year','m/year','mm','m']
    positive_direction: Literal['toward','away']
    reference: str = Field(min_length=1,max_length=300)
    @model_validator(mode='after')
    def metadata(self):
        if not self.reference.strip(): raise ValueError('InSAR reference information is required')
        if (self.quantity=='velocity') != self.unit.endswith('/year'): raise ValueError('quantity and unit are inconsistent')
        return self

class InsarAnomalyInput(InsarInput):
    absolute_threshold_mm: float = Field(gt=0)
    max_regions: int = Field(default=1000,ge=1,le=2000,strict=True)
    @field_validator('absolute_threshold_mm',mode='before')
    @classmethod
    def numeric(cls,v):
        if not finite_web_number(v): raise ValueError('threshold must be finite number')
        return v

class StacSearch(StrictModel):
    endpoint: str = Field(default='https://earth-search.aws.element84.com/v1',max_length=2048)
    collection: str = Field(default='sentinel-2-l2a',min_length=1,max_length=128,pattern=r'^[a-zA-Z0-9_-]+$')
    bbox: tuple[float,float,float,float]
    datetime: str = Field(default='2024-01-01T00:00:00Z/2024-02-01T00:00:00Z',max_length=128)
    limit: int = Field(default=8,ge=1,le=20,strict=True)
    @field_validator('bbox',mode='before')
    @classmethod
    def numeric(cls,v): return ClipInput.bbox_numeric(v)
    @model_validator(mode='after')
    def constraints(self):
        w,s,e,n=self.bbox
        if not -180<=w<e<=180 or not -90<=s<n<=90: raise ValueError('invalid WGS84 bbox')
        parts=self.datetime.split('/')
        if len(parts) not in (1,2): raise ValueError('datetime must be ISO time or bounded interval')
        dates=[datetime.fromisoformat(x.replace('Z','+00:00')) for x in parts]
        if any(x.tzinfo is None for x in dates) or len(dates)==2 and dates[0]>dates[1]: raise ValueError('datetime must be ordered with timezone')
        return self
