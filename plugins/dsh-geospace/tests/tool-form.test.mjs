import test from 'node:test';
import assert from 'node:assert/strict';
import { formKind, initialScalarValue, parseIntegerList, parseScalar, preferredLayer, queryFieldValues, resolveInput, validateForm } from '../src/workbench/toolForm.mjs';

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
