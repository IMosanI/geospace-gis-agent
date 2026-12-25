import test from 'node:test';
import assert from 'node:assert/strict';
import { cartographyKind, cartographySourceValues, formKind, initialScalarValue, mapDownloadName, parseIntegerList, parseNumberList, parseScalar, preferredLayer, queryFieldValues, resolveInput, validateCartographyForm, validateForm } from '../src/workbench/toolForm.mjs';

const bbox = { type: 'array', minItems: 4, maxItems: 4, prefixItems: Array.from({ length: 4 }, () => ({ type: 'number' })) };
const querySchema = { properties: { field: { anyOf: [{ type: 'string' }, { type: 'null' }] }, value: {}, operator: { type: 'string' }, bbox: { anyOf: [bbox, { type: 'null' }] } } };
const source = { kind: 'dataset', id: 'selected' };
const queryFields = [{ name: 'height', type: 'number' }, { name: 'name', type: 'string' }, { name: 'active', type: 'boolean' }, { name: '', type: 'string' }, { name: 'mixed', type: 'mixed' }];

test('query input preserves scalar types and meaningful falsy values in submitted JSON', () => {
  for (const [field, type, raw, expected] of [['height', 'number', '0', 0], ['name', 'string', '', ''], ['active', 'boolean', 'false', false], ['', 'string', '2', '2']]) {
    const input = { source, field, operator: 'eq', value: parseScalar(raw, type) };
    assert.equal(validateForm(querySchema, input, 'vector.query', queryFields), '');
    assert.equal(JSON.parse(JSON.stringify(input)).value, expected);
  }
  assert.equal(parseScalar('', 'number'), undefined);
  assert.equal(parseScalar(' ', 'number'), undefined);
  assert.equal(parseScalar('Infinity', 'number'), undefined);
  assert.equal(parseScalar('true', 'boolean'), true);
  assert.equal(parseScalar('not a boolean', 'boolean'), undefined);
});

test('field and source transitions remove stale query comparisons, including empty field names', () => {
  const prior = { source, field: 'height', operator: 'gte', value: 12, bbox: [1, 2, 3, 4] };
  assert.deepEqual(queryFieldValues(prior, ''), { source, field: '', operator: 'eq', bbox: [1, 2, 3, 4] });
  assert.deepEqual(queryFieldValues({ ...prior, source: { kind: 'dataset', id: 'other' } }, undefined), { source: { kind: 'dataset', id: 'other' }, bbox: [1, 2, 3, 4] });
  assert.equal(prior.value, 12);
});

test('query validation rejects missing comparisons, stale fields and incompatible scalar operators', () => {
  assert.match(validateForm(querySchema, { source, field: 'height', operator: 'eq' }, 'vector.query', queryFields), /比较值/);
  assert.match(validateForm(querySchema, { source, field: 'old', operator: 'eq', value: 1 }, 'vector.query', queryFields), /当前图层/);
  assert.match(validateForm(querySchema, { source, field: 'height', operator: 'eq', value: '1' }, 'vector.query', queryFields), /类型一致/);
  assert.match(validateForm(querySchema, { source, field: 'active', operator: 'gte', value: false }, 'vector.query', queryFields), /数值/);
  assert.match(validateForm(querySchema, { source, field: 'height', operator: 'contains', value: 1 }, 'vector.query', queryFields), /字符串/);
  assert.equal(validateForm(querySchema, { source, field: 'mixed', operator: 'gte', value: 1 }, 'vector.query', queryFields), '');
  assert.match(validateForm(querySchema, { source, operator: 'eq', value: 1 }, 'vector.query', queryFields), /先选择字段/);
  assert.match(validateForm(querySchema, {}, 'vector.query', queryFields), /输入图层/);
});

test('geographic range validation respects required clip range and optional query range', () => {
  const clipSchema = { properties: { bbox }, required: ['bbox'] };
  assert.equal(formKind('bbox', resolveInput(querySchema, querySchema.properties.bbox), 'vector.query'), 'bbox');
  assert.equal(validateForm(querySchema, { source }, 'vector.query', queryFields), '');
  assert.equal(validateForm(clipSchema, { bbox: [114, 22, 115, 23] }, 'raster.clip'), '');
  for (const invalid of [undefined, [114, '', 115, 23], [115, 22, 114, 23], [114, 23, 115, 23], [-181, 22, 115, 23], [114, 22, 115, 86], [114, 22, 115, Infinity]]) assert.notEqual(validateForm(clipSchema, { bbox: invalid }, 'raster.clip'), '');
  assert.equal(validateForm(querySchema, { source, bbox: [114, 85, 115, 86] }, 'vector.query', queryFields), '');
});

test('quality classes accept comma separated integer categories and reject malformed or oversized input', () => {
  assert.deepEqual(parseIntegerList('4, 5, 6'), { value: [4, 5, 6] });
  assert.deepEqual(parseIntegerList('0,255'), { value: [0, 255] });
  assert.deepEqual(parseIntegerList(' '), { value: undefined });
  for (const invalid of ['4,', '4,,5', '4.5', '-1', '256', '1e2', '[4,5]', Array.from({ length: 33 }, () => '4').join(',')]) assert.ok(parseIntegerList(invalid).error, invalid);
});

test('unsupported required objects stay blocked while scalar limits match strict numeric inputs', () => {
  assert.match(validateForm({ properties: { payload: { type: 'object' } }, required: ['payload'] }, {}, 'other'), /尚不支持/);
  const schema = { properties: { band: { type: 'integer', minimum: 1, maximum: 16 } }, required: ['band'] };
  assert.equal(validateForm(schema, { band: 1 }, 'raster.index'), '');
  for (const invalid of [undefined, 0, 17, 1.5, true, Infinity]) assert.notEqual(validateForm(schema, { band: invalid }, 'raster.index'), '');
});

test('DEM height unit requires explicit confirmation while other schema defaults remain available', () => {
  const unit = { type: 'string', enum: ['m', 'km', 'cm', 'mm', 'ft', 'us-ft'] };
  assert.equal(initialScalarValue('elevation_unit', unit, unit, true), undefined);
  assert.equal(initialScalarValue('index', { type: 'string', enum: ['NDVI', 'NDWI'] }, { type: 'string', enum: ['NDVI', 'NDWI'] }, true), 'NDVI');
  assert.equal(initialScalarValue('z_factor', { default: 1 }, { type: 'number' }, false), 1);
  assert.equal(initialScalarValue('multidirectional', { default: false }, { type: 'boolean' }, false), false);
  assert.notEqual(validateForm({ properties: { elevation_unit: unit }, required: ['elevation_unit'] }, {}, 'terrain.slope'), '');
  assert.equal(validateForm({ properties: { elevation_unit: unit }, required: ['elevation_unit'] }, { elevation_unit: 'km' }, 'terrain.slope'), '');
  assert.notEqual(validateForm({ properties: { elevation_unit: unit }, required: ['elevation_unit'] }, { elevation_unit: 'unknown' }, 'terrain.slope'), '');
});

test('new dialogs choose a compatible selected layer and fall back only when selection is incompatible', () => {
  const layers = [{ id: 'first', resource: { kind: 'dataset', id: 'a' } }, { id: 'selected', resource: { kind: 'dataset', id: 'b' } }];
  assert.equal(preferredLayer(layers, 'selected'), layers[1]);
  assert.equal(preferredLayer(layers, 'raster-not-in-vector-options'), layers[0]);
  assert.equal(preferredLayer([], 'selected'), undefined);
});

test('buffer source is mandatory in the layer-only panel and removed reference choices cannot be submitted', () => {
  const schema = { properties: { source: { type: 'object', properties: { kind: { enum: ['dataset', 'artifact'] }, id: { type: 'string' } } }, distance: { type: 'number' }, unit: { type: 'string' } } };
  for (const references of [[], [{ kind: 'raster', id: 'only-raster' }]]) assert.match(validateForm(schema, { distance: 1000, unit: 'm' }, 'vector.buffer', [], { source: references }), /输入图层/);
  assert.match(validateForm(schema, { source, distance: 1000, unit: 'm' }, 'vector.buffer', [], { source: [] }), /已失效/);
  assert.equal(validateForm(schema, { source, distance: 1000, unit: 'm' }, 'vector.buffer', [], { source: [source] }), '');
  assert.match(validateForm(schema, { source: { ...source, kind: 'raster' }, distance: 1000, unit: 'm' }, 'vector.buffer', [], { source: [source] }), /已失效/);
});

const vectorRef = { type: 'object', properties: { kind: { enum: ['dataset', 'artifact'] }, id: { type: 'string' } } };
const rasterRef = { type: 'object', properties: { kind: { enum: ['raster', 'artifact'] }, id: { type: 'string' } } };
const tuple = (count, type = 'number') => ({ type: 'array', minItems: count, maxItems: count, prefixItems: Array.from({ length: count }, () => ({ type })) });
const mapSchema = { required: ['source'], properties: {
  source: vectorRef, field: { type: 'string' }, normalize_by: { type: 'string' }, size_field: { type: 'string' }, label_field: { type: 'string' },
  breaks: { type: 'array', maxItems: 12, items: { type: 'number' } }, extent: tuple(4), figsize: tuple(2), rgb: tuple(3, 'integer'), stretch_pct: tuple(2),
  basemap: { type: 'array', maxItems: 6, items: { enum: ['coastline', 'borders', 'land', 'ocean', 'lakes', 'rivers'] } }, overlays: { type: 'array', maxItems: 4, items: vectorRef }, hillshade: rasterRef,
  dpi: { type: 'integer', minimum: 48, maximum: 600 }, title: { type: 'string', maxLength: 120 }, gamma: { type: 'number', exclusiveMinimum: .1, maximum: 5 },
} };
const mapFields = [...queryFields, { name: 'total', type: 'number' }];
const rasterSource = { kind: 'raster', id: 'raster-a' };
const mapReferences = { source: [source, rasterSource], overlays: [source], hillshade: [rasterSource] };
const validateMap = (values, toolId = 'map.thematic') => validateCartographyForm(mapSchema, { source, ...values }, toolId, mapFields, mapReferences, 4);

test('cartography scalar field choices preserve empty names while null remains single-color; source changes clear dependent choices', () => {
  assert.equal(validateMap({ field: null }), '');
  assert.equal(validateMap({ field: '', scheme: 'categorical' }), '');
  assert.match(validateMap({ field: 'deleted', scheme: 'categorical' }), /存在的字段/);
  assert.match(validateMap({ field: '', scheme: 'quantile' }), /类别分级/);
  const changed = cartographySourceValues({ source, field: '', normalize_by: 'total', size_field: 'height', label_field: 'name', title: '保留标题', scheme: 'quantile' }, rasterSource);
  assert.deepEqual(changed, { source: rasterSource, title: '保留标题', scheme: 'quantile' });
});

test('cartography numeric list parsing accepts finite floats and enforces tuple sizes without JSON', () => {
  assert.deepEqual(parseNumberList('-2.5, 0, 1e-3'), { value: [-2.5, 0, .001] });
  assert.deepEqual(parseNumberList('1,2,3', { length: 3, integer: true }), { value: [1, 2, 3] });
  assert.deepEqual(parseNumberList(' '), { value: undefined });
  for (const raw of ['1,,2', '1,', '[1,2]', 'NaN', 'Infinity', '0x10']) assert.ok(parseNumberList(raw).error, raw);
  assert.ok(parseNumberList('1,2', { length: 3 }).error);
  assert.ok(parseNumberList('1,2.5,3', { length: 3, integer: true }).error);
  assert.ok(parseNumberList(Array.from({ length: 13 }, () => '1').join(',')).error);
});

test('manual thematic breaks, normalization, symbol ranges and legacy method overrides respect model constraints', () => {
  assert.equal(validateMap({ field: 'height', scheme: 'manual', breaks: [-1.5, 0, 2.5] }), '');
  assert.match(validateMap({ field: 'height', scheme: 'manual' }), /严格递增/);
  assert.match(validateMap({ field: 'height', scheme: 'manual', breaks: [1, 1] }), /严格递增/);
  assert.match(validateMap({ field: 'height', scheme: 'quantile', method: 'manual' }), /严格递增/);
  assert.match(validateMap({ normalize_by: 'area' }), /先选择专题字段/);
  assert.equal(validateMap({ field: 'height', normalize_by: 'area' }), '');
  assert.match(validateMap({ field: 'height', scheme: 'categorical', normalize_by: 'total' }), /不能归一化/);
  assert.match(validateMap({ field: 'height', size_min: 100, size_max: 10 }), /最小符号面积/);
  assert.match(validateMap({ size_field: 'name' }), /数值字段/);
});

test('RGB, stretch and continuous raster ranges reject incompatible or incomplete display settings', () => {
  assert.equal(validateMap({ source: rasterSource, rgb: [1, 2, 3], stretch_pct: [2, 98] }, 'map.raster'), '');
  for (const rgb of [[1, 2], [1, 2, 5], [1, 2.5, 3], [0, 2, 3], [1, '', 3]]) assert.notEqual(validateMap({ source: rasterSource, rgb }, 'map.raster'), '');
  assert.match(validateMap({ source: rasterSource, stretch_pct: [98, 2] }, 'map.raster'), /百分位/);
  assert.match(validateMap({ source: rasterSource, vmin: 1 }, 'map.raster'), /一起填写/);
  assert.match(validateMap({ source: rasterSource, vmin: 2, vmax: 1 }, 'map.raster'), /下限 < 上限/);
  assert.equal(validateMap({ source: rasterSource, vmin: -1, vmax: 1 }, 'map.raster'), '');
  for (const conflicting of [{ rgb: [1, 2, 3] }, { gamma: 2 }, { vmin: 0, vmax: 1 }]) assert.match(validateMap({ source: rasterSource, categorical: true, ...conflicting }, 'map.raster'), /类别栅格/);
});

test('cartography vector overlays and raster shade use real compatible references; optional unknown controls cannot silently disappear', () => {
  assert.equal(validateMap({ basemap: ['land', 'coastline'], overlays: [source], hillshade: rasterSource }), '');
  assert.match(validateMap({ overlays: Array.from({ length: 5 }, () => source) }), /最多选择 4/);
  assert.match(validateMap({ overlays: [{ kind: 'dataset', id: 'removed' }] }), /有效矢量图层/);
  assert.match(validateMap({ hillshade: source }), /已失效/);
  assert.match(validateMap({ basemap: ['unknown'] }), /背景要素/);
  assert.match(validateMap({ basemap: ['land', 'land'] }), /背景要素/);
  assert.match(validateCartographyForm({ ...mapSchema, properties: { ...mapSchema.properties, future: { type: 'object' } } }, { source }, 'map.thematic', mapFields, mapReferences), /尚不支持/);
  assert.equal(cartographyKind('overlays', mapSchema.properties.overlays), 'overlays');
});

test('map canvas, clipping extent, colors and download filenames are bounded before submitting', () => {
  assert.equal(validateMap({ preset: 'web', figsize: [10, 7.5], dpi: 96, extent: [114, 22, 115, 23], fmt: 'pdf', output: '地图.pdf', background: '#aabbCC' }), '');
  for (const invalid of [{ figsize: [1, 8] }, { figsize: [24, 24], dpi: 600 }, { dpi: 601 }, { extent: [-170, 0, 170, 10] }, { extent: [114, '', 115, 23] }, { output: '../地图.png' }, { fmt: 'pdf', output: '地图.png' }, { background: 'red' }, { title: 'x'.repeat(121) }]) assert.notEqual(validateMap(invalid), '', JSON.stringify(invalid));
  assert.match(validateMap({ title: 'bad\u0000title' }), /控制字符/);
});

test('map downloads select the chosen format and use final binary media types instead of always naming SVG', () => {
  for (const fmt of ['png', 'svg', 'pdf', 'jpg']) assert.equal(mapDownloadName('地图.json', { fmt }), '地图.' + fmt);
  assert.equal(mapDownloadName('地图.svg', {}, 'image/png'), '地图.png');
  assert.equal(mapDownloadName('地图.json', {}, 'application/pdf'), '地图.pdf');
  assert.equal(mapDownloadName('地图.png', {}, 'image/jpeg'), '地图.jpg');
  assert.equal(mapDownloadName('地图', { format: 'pdf' }), '地图.pdf');
  assert.equal(mapDownloadName('任务结果.json', { type: 'MapLayout', format: 'pdf', filename: '用户指定.pdf' }), '用户指定.pdf');
  assert.equal(mapDownloadName('高程.json', { type: 'RasterResult' }), '高程.tif');
});

test('publication controls validate fixed class domains, exact colors and revision reuse without mutating history', async () => {
  const {parseCategoryLabels, cartographyRevision}=await import('../src/workbench/toolForm.mjs');
  assert.deepEqual(parseCategoryLabels('0=#ecebe5\n1=#2476ab',true), {value:{'0':'#ecebe5','1':'#2476ab'}});
  assert.match(parseCategoryLabels('0=#aaaaaa\n0.0=#bbbbbb',true).error,/重复/);
  assert.match(parseCategoryLabels('1=water',true).error,/RRGGBB/);
  const schema={...mapSchema,properties:{...mapSchema.properties,layout_style:{type:'string',enum:['standard','publication']},class_min:{type:'number'},category_colors:{type:'object',additionalProperties:{type:'string'}}}};
  assert.equal(validateCartographyForm(schema,{source,field:'height',scheme:'manual',class_min:0,breaks:[1,3,5],layout_style:'publication'},'map.thematic',mapFields,mapReferences,4),'');
  assert.match(validateCartographyForm(schema,{source,field:'height',scheme:'manual',class_min:2,breaks:[1,3,5]},'map.thematic',mapFields,mapReferences,4),/固定下限/);
  assert.match(validateCartographyForm(schema,{source,category_colors:{0:'#fff000'}},'map.raster',mapFields,mapReferences,4),/类别模式/);
  const task={project_id:'one',request:{tool_id:'map.raster',implementation_id:'python',output_name:'水体图',input:{source:rasterSource,title:'水体分布',category_colors:{0:'#ecebe5',1:'#2476ab'},layout_style:'publication',unknown:12}}};
  const revision=cartographyRevision(task,'one','map.raster',schema);
  assert.equal(revision.values.unknown,undefined);assert.equal(revision.values.title,'水体分布');
  revision.values.category_colors[0]='#ffffff';assert.equal(task.request.input.category_colors[0],'#ecebe5');
  assert.equal(cartographyRevision(task,'other','map.raster',schema),null);
  assert.equal(cartographyRevision(task,'one','map.thematic',schema),null);
});
