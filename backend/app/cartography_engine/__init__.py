"""Composed cartography registrations, independent from any client or Agent host."""
from ..registry import Registration,StagedResult
from ..schemas import GeoToolSpec
from .models import ThematicInput,RasterMapInput,CapabilitiesInput,SCHEMES,PRESETS
from .projection import PROJECTIONS

def capabilities(data,store):
    from matplotlib import colormaps
    return StagedResult({'type':'DatasetSummary','name':'Cartography capabilities','classification_schemes':list(SCHEMES),'presets':{name:{'width_inches':v[0],'height_inches':v[1],'dpi':v[2]} for name,v in PRESETS.items()},'projections':list(PROJECTIONS)+['epsg:code'],'formats':['png','svg','pdf','jpg'],'colormaps':list(colormaps),'basemap':['coastline','borders','land','ocean','lakes','rivers'],'limits':{'vector_features':2000,'overlay_features':4000,'overlays':4,'canvas_pixels':20_000_000,'raster_map_pixels':2_000_000,'categories':32,'scene_densified_coordinates':300_000},'notes':['Versioned DataRef inputs replace unrestricted file paths','Natural Earth offline 1:110m context only','Non-crossing regional extents; global / antimeridian maps pending','CJK font required when map labels contain Chinese']},[])

def thematic(data,store):
    from .vector import thematic as run
    return run(data,store)

def raster_map(data,store):
    from .raster import raster_map as run
    return run(data,store)

def registrations():
    definitions=[('map.thematic','Thematic vector map','Render numeric or categorical vector maps with 12 classification methods, real projection, versioned overlays and PNG/SVG/PDF/JPG export.',ThematicInput,thematic,('source',),{}),('map.raster','Raster map','Render calibrated single-band or RGB raster maps with real reprojection, masks, categorical nearest resampling, stretch/gamma and aligned hillshade.',RasterMapInput,raster_map,('source','hillshade'),{'source':'raster','hillshade':'raster'}),('map.capabilities','Cartography capabilities','List actual classification schemes, projections, palettes, formats, offline context and resource limits.',CapabilitiesInput,capabilities,(),{})]
    result=[]
    for id,name,description,model,handler,slots,types in definitions:
        spec=GeoToolSpec(id=id,name=name,description=description,input_schema=model.model_json_schema(),version='1.0.0',output_kind='DatasetSummary' if id=='map.capabilities' else 'MapLayout',output_media_type='application/json')
        result.append(Registration(spec,model,handler,slots,reference_types=types,reference_lists=('overlays',) if id!='map.capabilities' else (),eligibility=lambda primary,secondary:False))
    return result
