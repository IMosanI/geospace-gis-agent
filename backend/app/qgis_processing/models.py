"""Host neutral QGIS execution: resource bindings replace arbitrary input paths."""
import json,re
from typing import Any
from pydantic import Field,field_validator,model_validator
from ..schemas import StrictModel,DataRef
from ..resource_models import RasterRef
from ..json_values import validate_web_json_numbers

class QgisRunInput(StrictModel):
    algorithm_id: str = Field(pattern='^native:[a-z][a-z0-9_]*$',max_length=120)
    sources: list[DataRef] = Field(default_factory=list,max_length=8)
    rasters: list[RasterRef] = Field(default_factory=list,max_length=8)
    bindings: dict[str,str | list[str]] = Field(default_factory=dict,description='QGIS input parameter -> vector:N or raster:N; lists for multiple layers')
    parameters: dict[str,Any] = Field(default_factory=dict,description='Only metadata-validated scalar/field/enum/CRS parameters; no paths, scripts or dynamic expressions')
    output_parameter: str = Field(default='OUTPUT',pattern='^[A-Z][A-Z0-9_]*$',max_length=80)
    calculation_crs: str | None = Field(default=None,pattern='^EPSG:[0-9]{4,6}$',description='Optional projected metre CRS for vector inputs; otherwise regional UTM. Raster inputs keep their real grid/CRS.')

    @field_validator('bindings','parameters')
    @classmethod
    def names(cls,value):
        if len(value)>64 or any(not re.fullmatch('[A-Z][A-Z0-9_]{0,79}',key) for key in value):raise ValueError('invalid / excessive QGIS parameter names')
        validate_web_json_numbers(value)
        if len(json.dumps(value,allow_nan=False).encode())>32768:raise ValueError('QGIS parameters exceed 32 KiB')
        return value

    @model_validator(mode='after')
    def refs(self):
        used=set()
        for binding in self.bindings.values():
            values=binding if isinstance(binding,list) else [binding]
            if not values or len(values)>8:raise ValueError('layer bindings require 1–8 references')
            for ref in values:
                if not re.fullmatch('(vector|raster):[0-7]',ref):raise ValueError('invalid resource binding')
                kind,index=ref.split(':');index=int(index)
                if index>=len(self.sources if kind=='vector' else self.rasters):raise ValueError('binding references a missing resource')
                used.add(ref)
        expected={('vector:'+str(i)) for i in range(len(self.sources))}|{('raster:'+str(i)) for i in range(len(self.rasters))}
        if used!=expected:raise ValueError('every supplied resource must be bound to a QGIS input')
        if not expected:raise ValueError('QGIS execution requires at least one project resource')
        if set(self.bindings)&set(self.parameters):raise ValueError('resource and scalar parameters overlap')
        return self
