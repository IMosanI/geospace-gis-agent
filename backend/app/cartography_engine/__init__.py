"""Composed cartography registrations, independent from any client or Agent host."""
from ..registry import Registration, SourceState, StagedResult
from ..schemas import GeoToolSpec
from .models import ThematicInput, RasterMapInput, CapabilitiesInput, SCHEMES, PRESETS
from .projection import PROJECTIONS, choose


def _attr(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def check_overlays(sources):
    count=sum(_attr(state.descriptor,'feature_count',0) or 0 for state in sources.get('overlays',[]))
    if count>4000:
        raise ValueError(f'叠加图层共 {count} 个要素，超过 4000 上限，请按研究区筛选后重试')


def preflight_thematic(data, sources):
    from matplotlib import colormaps

    if data.cmap not in colormaps:
        raise ValueError(f'unknown matplotlib colormap "{data.cmap}"')
    check_overlays(sources)
    state = sources['source']
    if data.field and data.scheme=='categorical' and getattr(state,'collection',None):
        from .classification import classify
        from .layout import palette
        values=[(f.get('properties') or {}).get(data.field) for f in state.collection['features']]
        palette(data.cmap,classify(values,'categorical')['actual_classes'])
    descriptor = state.descriptor
    feature_count = _attr(descriptor, 'feature_count', 0) or 0
    if feature_count > 2000:
        raise ValueError('thematic map supports at most 2000 features')

    if getattr(state, 'fields_known', True):
        raw_fields = _attr(descriptor, 'fields', ()) or ()
        field_names = {_attr(f, 'name') for f in raw_fields if _attr(f, 'name') is not None}
        if data.field is not None and data.field not in field_names:
            raise ValueError(f'unknown field "{data.field}"')
        if data.label_field is not None and data.label_field not in field_names:
            raise ValueError(f'unknown label_field "{data.label_field}"')
        if data.size_field is not None and data.size_field not in field_names:
            raise ValueError(f'unknown size_field "{data.size_field}"')
        if data.normalize_by is not None and data.normalize_by != 'area' and data.normalize_by not in field_names:
            raise ValueError(f'unknown normalize_by field "{data.normalize_by}"')

    bounds = data.extent or _attr(descriptor, 'bbox', None)
    if bounds is not None:
        choose(data.projection, bounds)
    return SourceState(descriptor, None)


def preflight_raster_map(data, sources):
    from matplotlib import colormaps

    check_overlays(sources)
    descriptor = sources['source'].descriptor
    count = _attr(descriptor, 'count', 1) or 1
    bands = data.rgb or (data.band,)
    for band in bands:
        if band > count:
            raise ValueError(f'selected band {band} exceeds raster band count {count}')
    from ..band_roles import categorical_band_role
    categorical=_attr(descriptor,'role') in ('classification','mask')
    if not data.rgb and getattr(descriptor,'bands',None):
        categorical=categorical or categorical_band_role(descriptor,data.band)
    if categorical and (data.rgb or data.gamma!=1 or data.vmin is not None):
        raise ValueError('分类栅格请使用离散图例，清除 RGB、伽马调整和连续色限')
    if not data.rgb and data.cmap not in colormaps:
        raise ValueError(f'unknown matplotlib colormap "{data.cmap}"')
    if data.hillshade is not None and 'hillshade' in sources and sources['hillshade'] is not None:
        hs_desc = sources['hillshade'].descriptor
        if (_attr(hs_desc, 'count', 1) or 1) != 1:
            raise ValueError('hillshade must have exactly one band')
    bounds = data.extent or _attr(descriptor, 'bounds', None)
    if bounds is not None:
        choose(data.projection, bounds)
    return SourceState(descriptor, None)


def capabilities(data, store):
    from matplotlib import colormaps
    return StagedResult({'type':'DatasetSummary','name':'Cartography capabilities','classification_schemes':list(SCHEMES),'presets':{name:{'width_inches':v[0],'height_inches':v[1],'dpi':v[2]} for name,v in PRESETS.items()},'projections':list(PROJECTIONS)+['epsg:code'],'layout_styles':['standard','publication'],'fixed_vector_class_domain':'manual breaks plus class_min','fixed_raster_category_domain':'category_colors','formats':['png','svg','pdf','jpg','tiff'],'colormaps':list(colormaps),'basemap':['coastline','borders','land','ocean','lakes','rivers'],'limits':{'vector_features':2000,'overlay_features':4000,'overlays':4,'canvas_pixels':20_000_000,'raster_map_pixels':2_000_000,'categories':32,'scene_densified_coordinates':300_000},'notes':['Versioned DataRef inputs replace unrestricted file paths','Natural Earth offline 1:110m context only','Non-crossing regional extents; global / antimeridian maps pending','CJK font required when map labels contain Chinese']},[])


def thematic(data, store):
    from .vector import thematic as run
    return run(data, store)


def raster_map(data, store):
    from .raster import raster_map as run
    return run(data, store)


def registrations():
    definitions = [
        ('map.thematic', 'Thematic vector map', 'Render numeric or categorical vector maps with 12 classification methods, real projection, versioned overlays and PNG/SVG/PDF/JPG export.', ThematicInput, thematic, ('source',), preflight_thematic, {}),
        ('map.raster', 'Raster map', 'Render calibrated single-band or RGB raster maps with real reprojection, masks, categorical nearest resampling, stretch/gamma and aligned hillshade.', RasterMapInput, raster_map, ('source', 'hillshade'), preflight_raster_map, {'source': 'raster', 'hillshade': 'raster'}),
        ('map.capabilities', 'Cartography capabilities', 'List actual classification schemes, projections, palettes, formats, offline context and resource limits.', CapabilitiesInput, capabilities, (), None, {}),
    ]
    result = []
    for id, name, description, model, handler, slots, preflight_fn, types in definitions:
        spec = GeoToolSpec(id=id, name=name, description=description, input_schema=model.model_json_schema(), version='1.1.0', output_kind='DatasetSummary' if id == 'map.capabilities' else 'MapLayout', output_media_type='application/json')
        result.append(Registration(spec, model, handler, slots, preflight=preflight_fn, reference_types=types, reference_lists=('overlays',) if id != 'map.capabilities' else (), eligibility=lambda primary, secondary: False))
    return result
