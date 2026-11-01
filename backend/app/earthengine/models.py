from datetime import date
from typing import Literal
from pydantic import Field,field_validator,model_validator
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
