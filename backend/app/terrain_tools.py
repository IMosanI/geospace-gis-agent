"""DEM analysis with explicit height units and metric horizontal derivatives."""
import math
from typing import Literal
import numpy as np
from pydantic import Field
from pyproj import CRS

from .resource_models import RasterInput
from .raster_core import opened, band_values, stats
from .raster_tools import generated, get, result
from .registry import Registration, SourceState
from .schemas import GeoToolSpec, GeoModuleSpec
from .modules import ModuleDefinition

UNIT_METERS = {'m':1.0, 'km':1000.0, 'cm':.01, 'mm':.001, 'ft':.3048, 'us-ft':1200/3937}
UNIT_NAMES = {'m':'m','meter':'m','meters':'m','metre':'m','metres':'m','km':'km','kilometer':'km','kilometers':'km','kilometre':'km','kilometres':'km','cm':'cm','centimeter':'cm','centimetre':'cm','mm':'mm','millimeter':'mm','millimetre':'mm','ft':'ft','foot':'ft','feet':'ft','us survey foot':'us-ft','us-ft':'us-ft'}

class TerrainInput(RasterInput):
    elevation_unit: Literal['m','km','cm','mm','ft','us-ft']
    z_factor: float = Field(default=1, gt=0, le=100, strict=True)

class SlopeInput(TerrainInput):
    unit: Literal['degree','percent'] = 'degree'

class AspectInput(TerrainInput):
    flat_slope_deg: float = Field(default=.1, ge=0, le=90, strict=True)

class HillshadeInput(TerrainInput):
    azimuth: float = Field(default=315, ge=0, le=360, strict=True)
    altitude: float = Field(default=45, ge=0, le=90, strict=True)
    multidirectional: bool = Field(default=False, strict=True)


def horizontal_grid(ds):
    crs = CRS.from_user_input(ds.crs)
    t = ds.transform
    if crs.is_projected:
        axes = crs.axis_info
        if len(axes) < 2 or axes[0].direction != 'east' or axes[1].direction != 'north':
            raise ValueError('DEM projected CRS must use east/north axes; reproject first')
        fx, fy = axes[0].unit_conversion_factor, axes[1].unit_conversion_factor
        if fx is None or fy is None or not math.isfinite(fx) or not math.isfinite(fy) or fx <= 0 or fy <= 0:
            raise ValueError('DEM horizontal CRS units are unavailable')
        matrix = (t.a*fx, t.b*fx, t.d*fy, t.e*fy)
        if not all(math.isfinite(v) for v in matrix) or abs(matrix[0]*matrix[3]-matrix[1]*matrix[2]) < 1e-20:
            raise ValueError('DEM metric affine grid is singular')
        return matrix, {'horizontal_method':'projected affine grid with CRS axis units', 'column_spacing_m':math.hypot(matrix[0],matrix[2]), 'row_spacing_m':math.hypot(matrix[1],matrix[3])}
    if not crs.is_geographic or t.b != 0 or t.d != 0 or t.a <= 0 or t.e >= 0:
        raise ValueError('geographic DEM must be north-up; reproject rotated grids first')
    if any(abs(axis.unit_conversion_factor-math.pi/180) > 1e-10 for axis in crs.axis_info[:2]):
        raise ValueError('geographic DEM angular units must be degrees')
    geod = crs.get_geod()
    longitude = t.c + t.a*ds.width/2
    latitudes = t.f + t.e*(np.arange(ds.height)+.5)
    longitudes = np.full(ds.height, longitude)
    _,_,east = geod.inv(longitudes-t.a/2,latitudes,longitudes+t.a/2,latitudes)
    _,_,north = geod.inv(longitudes,latitudes+abs(t.e)/2,longitudes,latitudes-abs(t.e)/2)
    east, north = np.asarray(east), np.asarray(north)
    if not np.isfinite(east).all() or not np.isfinite(north).all() or np.any(east<=0) or np.any(north<=0):
        raise ValueError('DEM geographic grid has invalid metric spacing')
    return (east,north), {'horizontal_method':'per-row ellipsoidal geographic spacing', 'column_spacing_range_m':[float(east.min()),float(east.max())], 'row_spacing_range_m':[float(north.min()),float(north.max())]}


def check_unit(declared,wanted):
    if declared and declared not in UNIT_NAMES:
        raise ValueError('raster band unit is not a supported elevation unit')
    if declared in UNIT_NAMES and UNIT_NAMES[declared] != wanted:
        raise ValueError('elevation_unit conflicts with the declared raster band unit')


def elevation(data, ds):
    if data.band > ds.count: raise ValueError('band index exceeds source')
    declared = (ds.units[data.band-1] or '').strip().lower()
    check_unit(declared,data.elevation_unit)
    values, valid = band_values(ds,data.band)
    factor = UNIT_METERS[data.elevation_unit]
    with np.errstate(over='ignore',invalid='ignore'):
        values = values * factor * data.z_factor
    if np.any(valid & ~np.isfinite(values)):
        raise ValueError('elevation conversion exceeds finite calculation range')
    valid &= np.isfinite(values)
    return values,valid, {'elevation_unit':data.elevation_unit,'height_unit_factor_to_m':factor,'z_factor':data.z_factor,'calibrated_once':True}


def derivatives(data, ds):
    if ds.width < 2 or ds.height < 2:
        raise ValueError('DEM derivatives require at least 2 rows and columns')
    values,valid,metadata = elevation(data,ds)
    spacing,details = horizontal_grid(ds)
    drow,dcol = np.gradient(np.where(valid,values,0),edge_order=1)
    if ds.crs.is_projected:
        a,b,d,e = spacing
        determinant = a*e-b*d
        east = (e*dcol-d*drow)/determinant
        north = (-b*dcol+a*drow)/determinant
    else:
        east = dcol/spacing[0][:,None]
        north = -drow/spacing[1][:,None]
    # Do not create cliffs by treating NoData as zero elevation or invent heights.
    supported = valid.copy()
    supported[1:-1] &= valid[:-2] & valid[2:]
    supported[0] &= valid[1]; supported[-1] &= valid[-2]
    supported[:,1:-1] &= valid[:,:-2] & valid[:,2:]
    supported[:,0] &= valid[:,1]; supported[:,-1] &= valid[:,-2]
    supported &= np.isfinite(east) & np.isfinite(north)
    return east,north,supported,{**metadata,**details,'derivative_method':'central finite differences; one-sided at outer edges','nodata_policy':'mask invalid centers and any required cardinal derivative neighbor','source_valid_count':int(valid.sum()),'excluded_count':int(valid.size-supported.sum())}


def describe_handler(data,store):
    descriptor,blob,source = get(data,store)
    with opened(blob) as ds:
        values,valid,metadata = elevation(data,ds)
        _,details = horizontal_grid(ds)
        return result(descriptor,source,{'selected_band':data.band,**metadata,**details,'elevation_statistics_m':stats(values,valid)})


def slope_handler(data,store):
    descriptor,blob,source = get(data,store)
    with opened(blob) as ds:
        east,north,valid,metadata = derivatives(data,ds)
        magnitude = np.hypot(east,north)
        values = np.degrees(np.arctan(magnitude)) if data.unit == 'degree' else magnitude*100
        return generated(values,valid,ds,descriptor,source,'Slope / '+descriptor.name,'slope',{**metadata,'output_unit':data.unit,**stats(values,valid)})


def aspect_handler(data,store):
    descriptor,blob,source = get(data,store)
    with opened(blob) as ds:
        east,north,valid,metadata = derivatives(data,ds)
        magnitude = np.hypot(east,north)
        slope = np.degrees(np.arctan(magnitude))
        values = np.degrees(np.arctan2(-east,-north)) % 360
        flat = (slope < data.flat_slope_deg) | (magnitude <= 1e-12)
        values[flat] = -1
        return generated(values,valid,ds,descriptor,source,'Aspect / '+descriptor.name,'aspect',{**metadata,'output_unit':'degree','aspect_convention':'downslope azimuth; north=0 east=90 south=180 west=270','azimuth_basis':'grid north for projected CRS; local geographic north for lon/lat','flat_value':-1,'flat_slope_deg':data.flat_slope_deg,'flat_count':int((flat&valid).sum()),**stats(values,valid)})


def hillshade_handler(data,store):
    descriptor,blob,source = get(data,store)
    with opened(blob) as ds:
        east,north,valid,metadata = derivatives(data,ds)
        denominator = np.sqrt(1+east*east+north*north)
        altitude = math.radians(data.altitude)
        azimuths = [225.,270.,315.,360.] if data.multidirectional else [data.azimuth]
        shades = []
        for azimuth in azimuths:
            angle = math.radians(azimuth)
            shades.append(np.clip((-east*math.sin(angle)*math.cos(altitude)-north*math.cos(angle)*math.cos(altitude)+math.sin(altitude))/denominator,0,1))
        intensity = np.clip(np.mean(shades,axis=0),0,1)
        values = np.floor(1+254*intensity)
        return generated(values,valid,ds,descriptor,source,'Hillshade / '+descriptor.name,'hillshade',{**metadata,'azimuth':data.azimuth,'altitude':data.altitude,'multidirectional':data.multidirectional,'light_azimuths':azimuths,'illumination_method':'nonnegative Lambert illumination per direction, then equal mean','azimuth_basis':'grid north for projected CRS; local geographic north for lon/lat','value_range':[1,255],'output_nodata':'NaN; valid backlit pixels retain value 1',**stats(values,valid)})


def preflight_info(data,sources):
    state = sources['source']
    if data.band > state.descriptor.count: raise ValueError('band index exceeds source')
    unit = (state.descriptor.bands[data.band-1].unit or '').strip().lower()
    check_unit(unit,data.elevation_unit)
    return state


def preflight(data,sources):
    state = preflight_info(data,sources)
    descriptor = state.descriptor
    if data.band > descriptor.count: raise ValueError('band index exceeds source')
    output_unit = data.unit if isinstance(data,SlopeInput) else 'degree' if isinstance(data,AspectInput) else None
    first = descriptor.bands[data.band-1].model_copy(update={'dtype':'float32','unit':output_unit,'index':1,'scale':1.0,'offset':0.0,'minimum':None,'maximum':None,'mean':None,'nodata':None,'nodata_is_nan':True})
    role = 'slope' if isinstance(data,SlopeInput) else 'aspect' if isinstance(data,AspectInput) else 'hillshade'
    return SourceState(descriptor.model_copy(update={'count':1,'bands':[first],'role':role}),fields_known=False)


def module_definition():
    items = []
    for id,name,model,handler in [
        ('terrain.describe','DEM elevation and metric grid information',TerrainInput,describe_handler),
        ('terrain.slope','DEM slope',SlopeInput,slope_handler),
        ('terrain.aspect','DEM downslope aspect',AspectInput,aspect_handler),
        ('terrain.hillshade','DEM hillshade',HillshadeInput,hillshade_handler)]:
        spec = GeoToolSpec(id=id,name=name,description=name+'; explicit elevation units, metric horizontal derivatives and masked NoData.',version='1.0.0',input_schema=model.model_json_schema(),output_kind='RasterResult',output_media_type='application/json')
        items.append(Registration(spec,model,handler,('source',),preflight if id!='terrain.describe' else preflight_info,reference_types={'source':'raster'},eligibility_context=lambda context: context.get('raster') is not None))
    return ModuleDefinition(GeoModuleSpec(id='terrain.analysis',name='DEM terrain analysis',version='1.0.0',description='Metric terrain analysis with explicit vertical units',tool_ids=[item.spec.id for item in items]),tuple(items))
