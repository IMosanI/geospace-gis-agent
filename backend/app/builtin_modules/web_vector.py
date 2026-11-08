"""First additional GeoLibre Web tools: 2D line simplification and vertices."""
from copy import deepcopy
from functools import partial
from pydantic import Field
from shapely.geometry import mapping
from ..data import MAX_FEATURES
from ..geometry import _coordinates, checked_collection
from ..registry import Registration, SourceState, resolve_source
from ..schemas import GeoToolSpec
from .vector_operations import UnaryInput, validate_source

LINES = {'LineString', 'MultiLineString'}


class SimplifyInput(UnaryInput):
    tolerance_degrees: float = Field(default=0.0001, gt=0, le=1, strict=True,
                                    description='Douglas-Peucker tolerance in EPSG:4326 degrees, not metres.')


def calculate(operation, data, body):
    geometries = validate_source(body)
    if any(geometry.geom_type not in LINES for geometry in geometries):
        raise ValueError('line simplification and vertex extraction require LineString/MultiLineString')
    features = []
    for index, (feature, geometry) in enumerate(zip(body['features'], geometries)):
        parts = [mapping(geometry.simplify(data.tolerance_degrees, preserve_topology=False))] if operation == 'simplify' else [
            {'type':'Point','coordinates':coordinate} for coordinate in _coordinates(feature['geometry']['coordinates'])]
        for vertex_index, part in enumerate(parts):
            if len(features) >= MAX_FEATURES:
                raise ValueError('result exceeds feature budget')
            output = deepcopy(feature)
            output.pop('bbox', None)
            output['geometry'] = part
            output['provenance'] = {'source_index':index,'source_id':feature.get('id')}
            if operation == 'vertices':
                output['provenance'].update(vertex_index=vertex_index,vertex_count=len(parts))
            features.append(output)
    metadata = {'operation':'simplify_degrees' if operation=='simplify' else operation,'source_count':len(body['features']),'matched_count':len(features),
                'output_crs':'EPSG:4326','calculation_crs':'EPSG:4326'}
    if operation == 'simplify':
        metadata['tolerance_degrees'] = data.tolerance_degrees
    return checked_collection({'type':'FeatureCollection','features':features,'metadata':metadata})


def execute(operation, data, store):
    _, body, source = resolve_source(store, data.source)
    return calculate(operation,data,body), [source]


def preflight(operation, data, sources):
    source = sources['source']
    if set(source.descriptor.geometry_types) - LINES:
        raise ValueError('source must contain only LineString/MultiLineString')
    if source.collection is not None:
        validate_source(source.collection)
    return SourceState(source.descriptor.model_copy(update={'geometry_types':['Point'] if operation=='vertices' else list(LINES)}),fields_known=source.fields_known)


def definitions():
    return [Registration(GeoToolSpec(id='vector.'+('simplify_degrees' if operation=='simplify' else operation),name=name,description=description,
                input_schema=model.model_json_schema(),version='1.0.0',output_kind='FeatureCollection',output_media_type='application/geo+json'),
                model,partial(execute,operation),('source',),partial(preflight,operation),
                lambda primary,secondary: primary is not None and set(primary.geometry_types)<=LINES)
            for operation,name,description,model in [
                ('simplify','Simplify lines','Douglas-Peucker simplification of strictly 2D WGS84 lines. Tolerance is in degrees; preserves attributes and IDs.',SimplifyInput),
                ('vertices','Extract line vertices','Extract all vertices of strictly 2D WGS84 lines, including repeated endpoints, preserving full attributes and IDs.',UnaryInput)]]
