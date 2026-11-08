import test from 'node:test';
import assert from 'node:assert/strict';
import { attributeFeatures, attributeColumns, attributeValue, formatAttribute, sortAttributeIndices, attributeVirtualRange } from '../src/workbench/attributeTable.mjs';
const feature = properties => ({ type: 'Feature', properties, geometry: null });
test('collects columns from every feature, including beyond former 200 limit', () => {
  const features = Array.from({length: 201}, () => feature({a: 1}));
  features.push(feature({late: true, a: 2}), feature(null));
  assert.deepEqual(attributeColumns(features), ['a', 'late']);
  assert.equal(attributeFeatures({type:'FeatureCollection', features}), features);
  assert.deepEqual(attributeFeatures(null), []);
});
test('renders empty, typed and structured values without integer precision loss', () => {
  assert.equal(formatAttribute(undefined), '');
  assert.equal(formatAttribute(null), 'NULL');
  assert.equal(formatAttribute(false), 'false');
  assert.equal(formatAttribute({x: [1, 2]}), '{"x":[1,2]}');
  assert.equal(formatAttribute('9007199254740993'), '9007199254740993');
});
test('stable sorting is numeric for numbers, lexical for strings, null last and nonmutating', () => {
  const features = [10, 2, 2, null, undefined, '9007199254740993', '9007199254740992', false, true, {a: 2}, {a: 1}].map(value => feature({value}));
  const snapshot = structuredClone(features);
  assert.deepEqual(sortAttributeIndices(features, 'value'), [7,8,1,2,0,6,5,10,9,3,4]);
  assert.deepEqual(sortAttributeIndices(features, 'value', 'desc'), [9,10,5,6,0,1,2,8,7,3,4]);
  assert.deepEqual(features, snapshot);
  assert.deepEqual(sortAttributeIndices(features, null), features.map((_, index) => index));
  assert.deepEqual(sortAttributeIndices([feature({}), feature(null), null], 'absent'), [0,1,2]);
});
test('virtual range handles start, final rows, empty data and out of bounds', () => {
  assert.deepEqual(attributeVirtualRange(0, 0, 160), {start:0,end:0,before:0,after:0});
  assert.deepEqual(attributeVirtualRange(100, -30, 56, 28, 0), {start:0,end:2,before:0,after:2744});
  assert.deepEqual(attributeVirtualRange(100, 2772, 56, 28, 0), {start:99,end:100,before:2772,after:0});
  assert.deepEqual(attributeVirtualRange(100, 99999, 56, 28, 0), {start:100,end:100,before:2800,after:0});
  assert.throws(() => attributeVirtualRange(10,0,10,0), RangeError);
});
test('20000 rows preserve all entries while rendering only a bounded window', () => {
  const features = Array.from({length:20000}, (_,index) => feature({value:20000-index}));
  const indices = sortAttributeIndices(features,'value');
  assert.equal(indices.length,20000);
  assert.equal(indices[0],19999);
  const range = attributeVirtualRange(indices.length,280000,160);
  assert.ok(range.end-range.start <= 19);
  assert.equal(range.before+(range.end-range.start)*28+range.after,20000*28);
  const last = attributeVirtualRange(indices.length,20000*28-160,160);
  assert.equal(last.end,20000);
});

test('special property names never expose inherited values in missing rows', () => {
  const own = feature(JSON.parse('{"__proto__":5,"toString":"real","constructor":false}'));
  const missing = feature({});
  const features = [missing, own, feature(null)];
  assert.deepEqual(attributeColumns(features), ['__proto__', 'toString', 'constructor']);
  for (const column of attributeColumns(features)) {
    assert.equal(attributeValue(missing, column), undefined);
    assert.equal(formatAttribute(attributeValue(missing, column)), '');
    assert.notEqual(attributeValue(own, column), undefined);
    assert.deepEqual(sortAttributeIndices(features, column), [1,0,2]);
    assert.deepEqual(sortAttributeIndices(features, column, 'desc'), [1,0,2]);
  }
});
