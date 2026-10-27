import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import GeoJSONReader from 'jsts/org/locationtech/jts/io/GeoJSONReader.js';
import DiscreteHausdorffDistance from 'jsts/org/locationtech/jts/algorithm/distance/DiscreteHausdorffDistance.js';
import { executeVector } from '../src/processing/vector.mjs';
import { caseFold } from '../src/processing/caseFold.mjs';
import { engineOptions, supportsBrowser } from '../src/processing/contract.mjs';
const cases = JSON.parse(await readFile(new URL('./fixtures/browser-vector-golden.json', import.meta.url)));
const reader = new GeoJSONReader();
for (const fixture of cases) test('browser agrees with Python golden: ' + fixture.name, () => {
  const result = executeVector(fixture);
  assert.equal(result.features.length, fixture.expected.features.length);
  assert.deepEqual(result.metadata, fixture.expected.metadata);
  const remaining = [...fixture.expected.features];
  result.features.forEach((feature, i) => {
    const actualGeometry = reader.read(feature.geometry);
    // GEOS/JTS may enumerate GeometryCollection parts in different orders.
    const index = remaining.findIndex(expected => expected.id === feature.id &&
      actualGeometry.getDimension() === reader.read(expected.geometry).getDimension() &&
      DiscreteHausdorffDistance.distance(actualGeometry, reader.read(expected.geometry)) < 1e-8);
    assert.ok(index >= 0, fixture.name + ' geometry match');
    const expected = remaining.splice(index, 1)[0];
    assert.deepEqual(feature.properties, expected.properties);
    assert.equal(feature.id, expected.id);
    const withoutOrder = value => value ? Object.fromEntries(Object.entries(value).filter(([key]) => key !== 'split_index')) : undefined;
    assert.deepEqual(withoutOrder(feature.provenance), withoutOrder(expected.provenance));
    const expectedGeometry = reader.read(expected.geometry);
    assert.equal(actualGeometry.getDimension(), expectedGeometry.getDimension());
    assert.ok(DiscreteHausdorffDistance.distance(actualGeometry, expectedGeometry) < 1e-8, fixture.name + ' coordinate tolerance');
    assert.ok(Math.abs(actualGeometry.getArea() - expectedGeometry.getArea()) <= Math.max(1e-15, expectedGeometry.getArea() * 1e-7), fixture.name + ' area tolerance');
  });
});
test('engine capability is pinned to the logical tool version, and preserves service choices', () => {
  assert.equal(supportsBrowser({ id: 'vector.buffer', version: '2.0.0' }), true);
  assert.equal(supportsBrowser({ id: 'vector.buffer', version: '3.0.0' }), false);
  assert.equal(supportsBrowser({ id: 'qgis.run', version: '2.0.0' }), false);
  assert.deepEqual(engineOptions({ id: 'vector.query', version: '2.1.0' }, [{ id: 'python', available: true }]).map(x => x.id), ['browser-jsts', 'python']);
});
test('Unicode contains uses case folding without equating booleans and numbers', () => {
  assert.equal(caseFold('Straße Σςσ Ꭰ'), 'strasse σσσ Ꭰ');
  assert.equal(caseFold('İ'), 'i\u0307');
});
test('invalid geometry, versions, parameters and references fail before producing a result', () => {
  const original = cases[0];
  for (const mutate of [
    value => { value.tool_version = 'future'; },
    value => { value.input.source = null; },
    value => { value.input.distance = true; },
    value => { value.input.distance = '500'; },
    value => { value.input.unit = 'degree'; },
    value => { value.input.distance = 100001; },
    value => { value.input.dissolve = 'yes'; },
    value => { value.input.script = 'arbitrary'; },
    value => { value.collections.source.features[0].geometry.coordinates[0] = Infinity; },
    value => { value.collections.source.features[4].geometry.coordinates[0].pop(); },
    value => { value.collections.source.features[0].properties.n = 9007199254740992; },
    value => { value.collections.extra = value.collections.source; },
  ]) { const value = structuredClone(original); mutate(value); assert.throws(() => executeVector(value)); }
  const badQuery = structuredClone(cases.find(x => x.name === 'number equality')); badQuery.input.value = 0; badQuery.input.operator = 'contains'; assert.throws(() => executeVector(badQuery), /字符串/);
});
test('browser metric buffers reject CRS ranges beyond the registered regional contract', () => {
  const original = cases[0];
  for (const points of [[[5.9, 10], [6.1, 10]], [[10, -.1], [10, .1]], [[10, 85]], [[179.999, 20]], [[10, 0], [10, 6]]]) {
    const value = structuredClone(original); value.collections.source.features = points.map(coordinates => ({ type: 'Feature', properties: null, geometry: { type: 'Point', coordinates } }));
    assert.throws(() => executeVector(value), /UTM|日期/);
  }
  const mask = structuredClone(cases.find(x => x.name === 'mixed clip')); mask.collections.right.features[0].geometry = { type: 'Point', coordinates: [114, 22] };
  assert.throws(() => executeVector(mask), /裁剪区域/);
});
test('input feature and vertex budgets reject complete oversized data without truncation', () => {
  const value = structuredClone(cases.find(x => x.name === 'full query'));
  value.collections.source.features = Array.from({ length: 10001 }, () => value.collections.source.features[0]);
  assert.throws(() => executeVector(value), /要素/);
  value.collections.source.features = [{ type: 'Feature', properties: null, geometry: { type: 'MultiPoint', coordinates: Array.from({ length: 100001 }, () => [114, 22]) } }];
  assert.throws(() => executeVector(value), /顶点/);
});
test('inputs are immutable across buffer, filtering and clipping', () => {
  for (const fixture of [cases[0], cases[6], cases[16]]) {
    const before = JSON.stringify(fixture); executeVector(fixture); assert.equal(JSON.stringify(fixture), before);
  }
});
test('query preserves zero altitude, buffer uses 2D metric output, and clip explicitly refuses altitude loss', () => {
  const query = structuredClone(cases.find(x => x.name === 'full query'));
  query.collections.source.features.forEach(f => f.geometry.coordinates.push(0));
  assert.ok(executeVector(query).features.every(f => f.geometry.coordinates.length === 3 && f.geometry.coordinates[2] === 0));
  const buffer = structuredClone(cases[0]); buffer.collections.source.features = [query.collections.source.features[0]];
  assert.equal(executeVector(buffer).features[0].geometry.coordinates[0][0].length, 2);
  const clip = structuredClone(cases.find(x => x.name === 'mixed clip')); clip.collections.left.features[0].geometry.coordinates.push(0);
  assert.throws(() => executeVector(clip), /保留高程/);
});

for(const [operator,expected] of [['gt',[120]],['gte',[100,120]],['lt',[80]],['lte',[80,100]]])test('browser strict query respects equality boundary for '+operator,()=>{
 const source={type:'FeatureCollection',features:[80,100,120,true,'120',null].map((value,i)=>({type:'Feature',geometry:{type:'Point',coordinates:[i,0]},properties:{pupils:value}}))};
 const result=executeVector({tool_id:'vector.query',tool_version:'2.1.0',input:{source:{kind:'dataset',id:'x'},field:'pupils',operator,value:100},collections:{source}});
 assert.deepEqual(result.features.map(f=>f.properties.pupils),expected);
});
