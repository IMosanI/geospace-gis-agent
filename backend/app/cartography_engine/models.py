"""Resource based cartography contracts; paths and remote tile URLs are not inputs."""
import re
from typing import Literal
from pydantic import Field, field_validator, model_validator
from ..schemas import StrictModel, DataRef
from ..json_values import finite_web_number
from ..raster_tools import RasterRef

SCHEMES = ('quantile','equal','natural_breaks','fisher_jenks','std_mean','percentiles','headtail','boxplot','geometric','pretty','manual','categorical')
PRESETS = {'web':(10,7.5,96),'print':(11.69,8.27,300),'a4_portrait':(8.27,11.69,300),'poster':(16.54,11.69,300),'slide':(13.33,7.5,200),'square':(8,8,300),'thumbnail':(4,3,96)}
POSITIONS = Literal['auto','lower_left','lower_right','upper_left','upper_right']
Scheme = Literal['quantile','equal','natural_breaks','fisher_jenks','std_mean','percentiles','headtail','boxplot','geometric','pretty','manual','categorical']

class OverlayRef(DataRef):
    label: str | None = Field(default=None, max_length=80)
    color: str | None = Field(default=None, pattern='^#[0-9a-fA-F]{6}$')
    show_legend: bool = True
    label_field: str | None = Field(default=None, max_length=120)


class LayoutInput(StrictModel):
    title: str = Field(default='GIS Map', max_length=120)
    subtitle: str = Field(default='', max_length=240)
    projection: str = Field(default='auto', max_length=40, description='auto, albers, lambert, utm, mercator, webmercator, platecarree, robinson, mollweide, polar_north, polar_south, orthographic, or epsg:code')
    extent: tuple[float,float,float,float] | None = Field(default=None, description='Optional WGS84 west, south, east, north; genuinely clips the displayed map')
    basemap: list[Literal['coastline','borders','land','ocean','lakes','rivers']] = Field(default_factory=list, max_length=6, description='Offline Natural Earth 1:110m context; unsuitable for local boundary analysis')
    overlays: list[OverlayRef] = Field(default_factory=list, max_length=4, description='Versioned vector resources drawn as boundary overlays')
    legend: bool = True
    legend_columns: int = Field(0, ge=0, le=6, description="0 chooses columns from printed width")
    editable_svg: bool = False
    axis_labels: bool = True
    legend_title: str = Field(default='', max_length=80)
    legend_loc: Literal['auto','outside right','outside left','outside bottom','lower right','lower left','upper right','upper left'] = 'auto'
    scalebar: bool = True
    scalebar_position: POSITIONS = 'auto'
    scalebar_units: Literal['km','m','mi'] = 'km'
    north_arrow: bool = True
    north_arrow_position: POSITIONS = 'auto'
    graticule: bool = True
    source_label: str = Field(default='', max_length=240, description='Human readable source / author / date footer, in addition to automatic resource provenance')
    layout_style: Literal['standard','publication'] = Field(default='standard', description='Publication: white paper, black neatline, readable cartographic labeling and strict layout checks')
    preset: Literal['web','print','a4_portrait','poster','slide','square','thumbnail'] = 'web'
    figsize: tuple[float,float] | None = None
    dpi: int | None = Field(default=None, ge=48, le=600, strict=True)
    fmt: Literal['png','svg','pdf','jpg','tiff'] = 'png'
    font_scale: float = Field(default=1, ge=0.5, le=2.5)
    background: str = '#f8f8f4'
    opacity: float = Field(default=1, ge=0, le=1)
    output: str | None = Field(default=None, min_length=1, max_length=120, description='Download filename only; never a filesystem path')

    @field_validator('font_scale','opacity',mode='before')
    @classmethod
    def number(cls,value):
        if value is not None and not finite_web_number(value):raise ValueError('map numbers must be finite numeric values')
        return value

    @field_validator('extent','figsize',mode='before')
    @classmethod
    def numeric_tuple(cls,value):
        if value is not None and (not isinstance(value,(list,tuple)) or any(not finite_web_number(item) for item in value)):raise ValueError('map tuples must contain finite numeric values')
        return value

    @field_validator('background', check_fields=False)
    @classmethod
    def color(cls, value):
        if not re.fullmatch('#[0-9a-fA-F]{6}', value): raise ValueError('color must be hex RGB')
        return value

    @field_validator('title','subtitle','source_label','legend_title')
    @classmethod
    def text(cls, value):
        if any(ord(c)<32 and c not in (chr(10),chr(9)) for c in value): raise ValueError('map text contains control characters')
        return value

    @field_validator('extent')
    @classmethod
    def bounds(cls, value):
        if value is not None and not (-180<=value[0]<value[2]<=180 and -90<=value[1]<value[3]<=90): raise ValueError('invalid WGS84 extent')
        if value is not None and value[2]-value[0]>180: raise ValueError('antimeridian / world spanning task extents are not yet supported')
        return value

    @model_validator(mode='after')
    def canvas(self):
        w,h,dpi = PRESETS[self.preset]
        w,h = self.figsize or (w,h)
        dpi = self.dpi or dpi
        if not (2<=w<=24 and 2<=h<=24) or w*h*dpi*dpi > 20_000_000: raise ValueError('canvas exceeds 20 megapixels or allowed size (2–24 inches)')
        if self.output and (any(c in self.output for c in ('/',chr(92),':')) or any(ord(c)<32 for c in self.output) or self.output in ('.','..')): raise ValueError('output must be a filename, not a path')
        if self.output and '.' in self.output and not self.output.lower().endswith(('.tif','.tiff') if self.fmt=='tiff' else '.'+self.fmt): raise ValueError('output extension must match fmt')
        return self

class ThematicInput(LayoutInput):
    source: DataRef
    field: str | None = Field(default=None, max_length=120, description='Numeric or categorical field; empty string is a valid field name; null means single color')
    scheme: Scheme = 'natural_breaks'
    classes: int = Field(default=5, ge=2, le=12, strict=True)
    breaks: list[float] | None = Field(default=None, max_length=12)
    class_min: float | None = Field(default=None, description='Fixed first lower bound for manual classes; permits empty classes and comparable map series')
    cmap: str = Field(default='YlOrRd', max_length=60)
    normalize_by: str | None = Field(default=None, max_length=120, description='area means geodesic area in square kilometres; otherwise a denominator field')
    symbol: Literal['auto','choropleth','proportional','graduated'] = 'auto'
    size_field: str | None = Field(default=None, max_length=120)
    size_min: float = Field(default=10, gt=0, le=2000)
    size_max: float = Field(default=350, gt=0, le=2000)
    edge_color: str = '#333333'
    edge_width: float = Field(default=0.3, ge=0, le=5)
    missing_color: str = '#d9d9d9'
    label_field: str | None = Field(default=None, max_length=120)
    method: Scheme | None = Field(default=None, description='Deprecated CCB alias for scheme; when specified it selects the effective scheme')

    @field_validator('size_min','size_max','edge_width','class_min',mode='before')
    @classmethod
    def symbol_number(cls,value):return cls.number(value)

    @field_validator('breaks',mode='before')
    @classmethod
    def numeric_breaks(cls,value):return cls.numeric_tuple(value)

    @field_validator('edge_color','missing_color')
    @classmethod
    def symbol_color(cls,value): return cls.color(value)

    @model_validator(mode='after')
    def classification(self):
        if self.method is not None: self.scheme=self.method
        if self.size_min>self.size_max: raise ValueError('size_min must not exceed size_max')
        if self.scheme=='manual' and (not self.breaks or any(a>=b for a,b in zip(self.breaks,self.breaks[1:]))): raise ValueError('manual classification requires strictly increasing breaks')
        if self.class_min is not None and (self.scheme!='manual' or self.field is None or self.class_min>self.breaks[0]): raise ValueError('class_min requires manual classification, a field and a lower bound <= first break')
        if self.normalize_by is not None and self.field is None: raise ValueError('normalization requires a field')
        if self.scheme=='categorical' and self.normalize_by is not None: raise ValueError('categorical values cannot be normalized')
        return self

def category_key(value):
    # Keep distinct float64 codes distinct, including near-equal decimal categories.
    num=float(value)
    return str(int(num)) if num.is_integer() else repr(num)

class RasterMapInput(LayoutInput):
    source: RasterRef
    band: int = Field(default=1, ge=1, le=16, strict=True)
    rgb: tuple[int,int,int] | None = None
    cmap: str = Field(default='viridis', max_length=60)
    categorical: bool = False
    category_colors: dict[str, str] | None = Field(default=None, description='Fixed category code to hex RGB color domain; absent classes remain in legend, unknown classes are rejected')
    category_labels: dict[str, str] | None = Field(default=None, description='Optional mapping from numeric category code to legend label when categorical is true')
    stretch: Literal['percent','minmax','stddev','none'] = 'percent'
    stretch_pct: tuple[float,float] = (2,98)
    vmin: float | None = None
    vmax: float | None = None
    gamma: float = Field(default=1, gt=0.1, le=5)
    nodata: float | None = None
    hillshade: RasterRef | None = Field(default=None, description='Optional single band hillshade resource; real reprojection aligns its cells to this map')
    hillshade_alpha: float = Field(default=0.45, ge=0, le=1)

    @field_validator('category_colors','category_labels',mode='before')
    @classmethod
    def check_category_labels(cls,value,info):
        if value is None:return None
        max_entries=32 if info.field_name=='category_colors' else 64
        if not isinstance(value,dict) or len(value)>max_entries:
            raise ValueError(f'{info.field_name} must be a mapping with at most {max_entries} entries')
        normalized={}
        for raw_key,raw_label in value.items():
            if isinstance(raw_key,bool):raise ValueError('category_labels keys must be finite numbers')
            if isinstance(raw_key,(int,float)):
                num=float(raw_key)
            elif isinstance(raw_key,str) and raw_key.strip():
                try:num=float(raw_key.strip())
                except ValueError:raise ValueError('category_labels keys must be finite numbers') from None
            else:
                raise ValueError('category_labels keys must be finite numbers')
            if not finite_web_number(num):raise ValueError('category_labels keys must be finite numbers')
            if not isinstance(raw_label,str):raise ValueError('category_labels values must be non-empty strings')
            text=raw_label.strip()
            if not text or len(text)>80 or any(ord(c)<32 and c not in ('\t','\n') for c in text):
                raise ValueError('category_labels values must be valid strings of 1..80 characters')
            if info.field_name=='category_colors' and not re.fullmatch('#[0-9a-fA-F]{6}',text):raise ValueError('category_colors values must be hex RGB colors')
            key=category_key(num)
            if key in normalized:raise ValueError('duplicate numeric category code')
            normalized[key]=text
        if info.field_name=='category_colors':
            from .layout import check_colors
            check_colors(list(normalized.values()))
        return normalized

    @field_validator('gamma','vmin','vmax','nodata','hillshade_alpha',mode='before')
    @classmethod
    def raster_number(cls,value):return cls.number(value)

    @field_validator('stretch_pct',mode='before')
    @classmethod
    def percentiles(cls,value):return cls.numeric_tuple(value)

    @field_validator('rgb',mode='before')
    @classmethod
    def rgb_bands(cls,value):
        if value is not None and (not isinstance(value,(list,tuple)) or any(type(item) is not int for item in value)):raise ValueError('RGB bands must be integers')
        return value

    @model_validator(mode='after')
    def display(self):
        if not 0<=self.stretch_pct[0]<self.stretch_pct[1]<=100: raise ValueError('invalid stretch percentiles')
        if (self.vmin is None)!=(self.vmax is None) or self.vmin is not None and self.vmin>=self.vmax: raise ValueError('vmin and vmax must be supplied together and vmin < vmax')
        if self.rgb and (any(not 1<=band<=16 for band in self.rgb) or self.categorical): raise ValueError('invalid RGB bands / categorical RGB is unsupported')
        if self.category_colors is not None and (not self.categorical or not self.category_colors): raise ValueError('category_colors requires a nonempty categorical raster color domain')
        if self.categorical and (self.gamma!=1 or self.vmin is not None): raise ValueError('categorical rendering does not accept gamma or continuous ranges')
        return self

class CapabilitiesInput(StrictModel):
    pass
