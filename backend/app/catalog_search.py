"""Deterministic, host-neutral retrieval over the currently registered tools.

No model is used. Localized aliases are declared by trusted modules; a hit is
only a candidate, never an execution or scientific eligibility decision.
"""
import hashlib
import json
import re
import unicodedata

from pydantic import Field, field_validator
from .schemas import StrictModel


class ToolSearchInput(StrictModel):
    query: str = Field(default='', max_length=500, strict=True)
    limit: int = Field(default=30, ge=1, le=100, strict=True)
    include_compact_schema: bool = Field(default=False, strict=True)
    project_id: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator('query')
    @classmethod
    def safe_query(cls, value):
        if any(unicodedata.category(char) == 'Cc' and char not in (chr(10), chr(13), chr(9)) for char in value):
            raise ValueError('query contains control characters')
        return value


STOP_WORDS = frozenset('a an and are as at be by can create explicit for from in into is it of on or requires selected source data dataset input output result results the to tool tools use with wgs84'.split())
ASCII_WORD = re.compile(r'[a-z][a-z0-9_]*')

TOOL_USAGE_GUIDANCE = {
    'vector.overlay_intersection': {'tier': 'primary', 'note': 'Standard vector intersection using source/overlay slots and preserving attributes from both layers.'},
    'vector.intersection': {'tier': 'legacy', 'preferred_tool': 'vector.overlay_intersection', 'note': 'Legacy clip using left/right slots (or ArcPy Clip). Prefer vector.overlay_intersection when attribute inheritance is needed.'},
    'vector.dissolve_field': {'tier': 'primary', 'note': 'Dissolve features grouped by field value and preserve attribute groupings.'},
    'vector.dissolve': {'tier': 'legacy', 'preferred_tool': 'vector.dissolve_field', 'note': 'Dissolves an entire polygon layer into one geometry with attributes cleared; prefer vector.dissolve_field to group by field.'},
    'vector.simplify': {'tier': 'primary', 'note': 'Topology-preserving simplification with metric tolerance in local UTM.'},
    'vector.simplify_degrees': {'tier': 'legacy', 'preferred_tool': 'vector.simplify', 'note': 'Simplifies using degree tolerance; prefer vector.simplify for meter units.'},
    'vector.extract_vertices': {'tier': 'primary', 'note': 'Extract vertices from both line and polygon geometries with part/ring/vertex indices.'},
    'vector.vertices': {'tier': 'legacy', 'preferred_tool': 'vector.extract_vertices', 'note': 'Line-only vertex extraction; prefer vector.extract_vertices.'},
    'raster.index': {'tier': 'primary', 'note': 'Compute NDVI, NDWI, MNDWI, or NDBI on multi-band rasters.'},
    'raster.ndvi': {'tier': 'specialized', 'preferred_tool': 'raster.index', 'note': 'Dedicated Red/NIR NDVI with optional SCL quality band masking.'},
    'map.thematic': {'tier': 'primary', 'note': 'Full choropleth/proportional vector cartography with PNG/SVG/PDF/JPG export.'},
    'map.compose': {'tier': 'legacy', 'preferred_tool': 'map.thematic', 'note': 'Simple single-color SVG layout; prefer map.thematic for classified thematic mapping.'},
}

TOOL_MINIMAL_EXAMPLES = {
    'raster.threshold': {'source': {'layer': '<raster_layer>'}, 'band': 1, 'minimum': 0.0, 'maximum': 1.0},
    'raster.otsu': {'source': {'layer': '<raster_layer>'}, 'band': 1},
    'raster.index': {'source': {'layer': '<multi_band_raster>'}, 'index': 'MNDWI', 'band_a': 2, 'band_b': 5},
    'raster.calculator': {
        'source': {'layer': '<base_raster>'},
        'expression': '(A - B) / (A + B)',
        'rasters': [
            {'alias': 'A', 'layer': '<raster_a>', 'band': 1},
            {'alias': 'B', 'layer': '<raster_b>', 'band': 1},
        ],
    },
    'raster.reclassify': {
        'source': {'layer': '<raster_layer>'},
        'band': 1,
        'rules': [{'minimum': -1.0, 'maximum': 0.0, 'value': 0}, {'minimum': 0.0, 'maximum': 1.0, 'value': 1}],
        'unmatched_policy': 'nodata',
    },
    'raster.change_matrix': {
        'before': {'layer': '<before_mask>'},
        'after': {'layer': '<after_mask>'},
        'before_band': 1,
        'after_band': 1,
    },
    'raster.weighted_mean': {
        'reference': {'layer': '<ref_raster>'},
        'rasters': [{'layer': '<norm_1>', 'weight': 0.6}, {'layer': '<norm_2>', 'weight': 0.4}],
    },
    'raster.road_cost': {'roads': {'layer': '<road_vector>'}, 'reference': {'layer': '<ref_raster>'}, 'cost_field': '<speed_cost_field>'},
    'vector.query': {'source': {'layer': '<vector_layer>'}, 'field': '<field_name>', 'operator': 'eq', 'value': '<val>'},
    'vector.multiple_ring_buffer': {'source': {'layer': '<vector_layer>'}, 'distances': [500, 1000, 2000], 'unit': 'm'},
    'vector.rasterize': {'source': {'layer': '<vector_layer>'}, 'reference': {'layer': '<ref_raster>'}, 'burn_value': 1, 'fill_value': 0},
    'map.thematic': {'source': {'layer': '<vector_layer>'}, 'field': '<numeric_field>', 'scheme': 'natural_breaks', 'classes': 5, 'cmap': 'YlOrRd', 'title': '专题图', 'preset': 'web', 'fmt': 'png'},
    'map.raster': {'source': {'layer': '<raster_layer>'}, 'categorical': True, 'category_labels': {'0': 'Non-Water', '1': 'Water'}, 'cmap': 'Blues', 'title': '分布图', 'preset': 'web', 'fmt': 'png'},
    'earthengine.s2_composite': {'bbox': [115.7, 28.4, 116.7, 29.7], 'start': '2024-06-01', 'end': '2024-09-01', 'band_preset': 'water', 'scale_m': 30},
    'qgis.run': {'algorithm_id': 'native:buffer', 'sources': {'INPUT': {'layer': '<vector_layer>'}}, 'parameters': {'DISTANCE': 0.01}, 'output_parameter': 'OUTPUT'},
}


def normalized(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def terms_for(spec):
    terms = {}
    def add(value, weight):
        value = normalized(value)
        if len(value) >= 2 and value not in STOP_WORDS:
            terms[value] = max(weight, terms.get(value, 0))
    add(spec.id, 20)
    add(spec.name, 10)
    for value in ASCII_WORD.findall(normalized(spec.id)):
        add(value, 5)
    for value in ASCII_WORD.findall(normalized(spec.name)):
        add(value, 4)
    for value in ASCII_WORD.findall(normalized(spec.description)):
        if len(value) >= 3: add(value, 1)
    for locale in spec.localizations.values():
        add(locale.name, 10)
        for alias in locale.aliases: add(alias, 7)
    return terms


def occurs(term, query):
    # ASCII token boundaries avoid e.g. SQL matching inside unrelated words.
    # CJK aliases match contiguous spans inside an ordinary Chinese sentence.
    left = r'(?<![a-z0-9_])' if term[0].isascii() and term[0].isalnum() else ''
    right = r'(?![a-z0-9_])' if term[-1].isascii() and term[-1].isalnum() else ''
    return re.search(left + re.escape(term) + right, query) is not None


def _resolve_node(schema, node):
    if not isinstance(node, dict):
        return {}
    if '$ref' in node:
        name = node['$ref'].rsplit('/', 1)[-1]
        base = _resolve_node(schema, (schema.get('$defs') or {}).get(name))
        return {**base, **{k: v for k, v in node.items() if k != '$ref'}}
    if 'anyOf' in node:
        non_null = [item for item in node['anyOf'] if item.get('type') != 'null']
        if len(non_null) == 1:
            base = _resolve_node(schema, non_null[0])
            return {**base, **{k: v for k, v in node.items() if k != 'anyOf'}}
    return node


def compact_schema_for(spec, registration=None):
    schema = spec.input_schema or {}
    props = schema.get('properties') or {}
    required = list(schema.get('required') or [])
    req_set = set(required)
    ref_slots = set(registration.reference_slots) if registration else set()
    ref_lists = set(registration.reference_lists) if registration else set()
    ref_types = registration.reference_types if registration else {}
    fields = {}
    for name, raw_prop in props.items():
        node = _resolve_node(schema, raw_prop)
        info = {'required': name in req_set}
        if 'enum' in node:
            info['type'] = 'enum'
            info['enum'] = node['enum'][:20]
        elif 'type' in node:
            info['type'] = node['type']
        elif 'anyOf' in node:
            info['type'] = '|'.join(_resolve_node(schema, b).get('type', 'object') for b in node['anyOf'] if b.get('type') != 'null')
        if name in ref_slots or name in ref_lists:
            info['ref_kind'] = ref_types.get(name, 'geometry')
            if name in ref_lists:
                info['is_list'] = True
        if 'default' in raw_prop and raw_prop['default'] is not None:
            info['default'] = raw_prop['default']
        elif 'default' in node and node['default'] is not None:
            info['default'] = node['default']
        desc = raw_prop.get('description') or node.get('description')
        if isinstance(desc, str) and desc.strip():
            info['description'] = desc.strip()[:140]
        fields[name] = info
    return {'required': required, 'fields': fields}


def project_fit_for(spec, registration, project_kinds):
    if registration is None or project_kinds is None:
        return None
    schema = spec.input_schema or {}
    req_set = set(schema.get('required') or [])
    required_kinds = []
    missing_kinds = []
    for slot in (*registration.reference_slots, *registration.reference_lists):
        if slot not in req_set:
            continue
        expected = registration.reference_types.get(slot, 'geometry')
        mapped = 'vector' if expected == 'geometry' else 'cloud' if expected == 'resource' else expected
        if mapped not in required_kinds:
            required_kinds.append(mapped)
        if not project_kinds.get(mapped) and mapped not in missing_kinds:
            missing_kinds.append(mapped)
    return {
        'compatible': len(missing_kinds) == 0,
        'required_input_kinds': required_kinds,
        'missing_kinds': missing_kinds,
    }


def search_tools(specs, request, *, project_kinds=None, registry_lookup=None):
    query = normalized(request.query)
    digest = hashlib.sha256(json.dumps([spec.model_dump(mode='json') for spec in specs],
        ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    hits = []
    for index, spec in enumerate(specs):
        terms = terms_for(spec)
        matched = [term for term in terms if query and occurs(term, query)]
        if query and not matched:
            continue
        score = sum(terms[term] for term in matched)
        if query in {normalized(spec.id), normalized(spec.name), *(normalized(v.name) for v in spec.localizations.values())}:
            score += 100
        reg = registry_lookup(spec.id) if registry_lookup else None
        fit = project_fit_for(spec, reg, project_kinds) if project_kinds is not None else None
        if query and fit and fit['compatible']:
            score += 0.5
        hits.append((score, index, spec, matched, reg, fit))
    hits.sort(key=lambda value: (-value[0], value[1]))
    results = []
    for score, index, spec, matched, reg, fit in hits[:request.limit]:
        entry = {
            **spec.model_dump(mode='json', exclude={'input_schema'}),
            'retrieval': {'score': score, 'matched_terms': matched[:32]},
        }
        if request.include_compact_schema:
            compact = compact_schema_for(spec, reg)
            if spec.id in TOOL_MINIMAL_EXAMPLES:
                compact['example'] = TOOL_MINIMAL_EXAMPLES[spec.id]
            entry['compact_schema'] = compact
            if spec.id in TOOL_USAGE_GUIDANCE:
                entry['guidance'] = TOOL_USAGE_GUIDANCE[spec.id]
        if fit is not None:
            entry['project_fit'] = fit
        results.append(entry)
    return {
        'tools': results,
        'matching_count': len(hits),
        'truncated': len(hits) > request.limit,
        'query': request.query,
        'search_strategy': 'lexical-v1',
        'catalog_version': 'sha256:' + digest,
    }
