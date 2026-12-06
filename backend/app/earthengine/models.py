from datetime import date
from typing import Literal
from pydantic import Field,field_validator,model_validator
from pyproj import CRS
from ..json_values import finite_web_number
from ..schemas import StrictModel,DataRef
from ..resource_models import ClipInput

COLLECTION='COPERNICUS/S2_SR_HARMONIZED'

class SceneRef(DataRef):
    kind: Literal['gee-scene']
    version: str=Field(min_length=1,max_length=128)

class Search(StrictModel):
    collection_id: Literal['COPERNICUS/S2_SR_HARMONIZED']
    bbox: tuple[float,float,float,float]
    start: date
    end: date
    limit: int=Field(default=5,ge=1,le=10,strict=True)
    @field_validator('bbox',mode='before')
    @classmethod
    def extent(cls,value):
        ClipInput.bbox_numeric(value)
        w,s,e,n=value
        if not -180<=w<e<=180 or not -80<=s<n<=84:raise ValueError('Provide a finite ordered WGS84 bbox within supported latitude limits')
        return value
    @model_validator(mode='after')
    def dates(self):
        if not 0<(self.end-self.start).days<=366:raise ValueError('Use an ordered interval of at most 366 days; end is exclusive')
        return self

class Ndvi(StrictModel):
    scene: SceneRef

class Composite(StrictModel):
    collection_id: Literal['COPERNICUS/S2_SR_HARMONIZED'] = COLLECTION
    bbox: tuple[float,float,float,float]
    start: date
    end: date
    band_preset: Literal['all_6band','water_4band','rgb_nir'] = 'all_6band'
    target_crs: str = Field(default='EPSG:32650', min_length=1, max_length=120)
    scale_m: float = Field(default=200.0, ge=10.0, le=1000.0, allow_inf_nan=False)
    max_cloud_percent: float = Field(default=40.0, ge=0.0, le=100.0, allow_inf_nan=False)
    reducer: Literal['median','mean','p25'] = 'median'
    quality_values: list[int] = Field(default_factory=lambda:[4,5,6], min_length=1, max_length=12)

    @field_validator('bbox',mode='before')
    @classmethod
    def extent(cls,value):
        ClipInput.bbox_numeric(value)
        w,s,e,n=value
        if not -180<=w<e<=180 or not -80<=s<n<=84:raise ValueError('Provide a finite ordered WGS84 bbox within supported latitude limits')
        return value

    @field_validator('scale_m','max_cloud_percent',mode='before')
    @classmethod
    def finite_scalar(cls,value):
        if not finite_web_number(value):raise ValueError('数值参数必须是有限实数')
        return value

    @field_validator('target_crs')
    @classmethod
    def projected_crs(cls,value):
        try:crs=CRS.from_user_input(value)
        except Exception:raise ValueError('目标坐标系无效') from None
        if not crs.is_projected or len(crs.axis_info)!=2 or any(abs(ax.unit_conversion_factor-1.0)>1e-6 for ax in crs.axis_info[:2]):
            raise ValueError('区域合成需要以米为单位的二维投影坐标系，例如 EPSG:32650')
        return crs.to_string()

    @field_validator('quality_values',mode='before')
    @classmethod
    def valid_scl(cls,value):
        if not isinstance(value,list) or not value or len(value)>12 or any(type(x) is not int or not 0<=x<=11 for x in value) or len(set(value))!=len(value):
            raise ValueError('SCL有效类别必须是 0–11 之间不重复的整数列表')
        return value

    @model_validator(mode='after')
    def dates(self):
        if not 0<(self.end-self.start).days<=366:raise ValueError('合成时间跨度必须在 1–366 天之间，且结束日期晚于开始日期')
        return self
