import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {executeWasm} from '../src/processing/wasm.mjs';
import {prepareOperations} from '../src/processing/operations.mjs';
const bytes=await readFile(new URL('../node_modules/geolibre-wasm/geolibre-cli.wasm',import.meta.url));
const source={type:'FeatureCollection',features:[{type:'Feature',id:'路',properties:{nested:{a:[true,null,'中文']},__gs_i:'user data'},geometry:{type:'MultiLineString',coordinates:[[[1,1],[2,1.01],[3,1]],[[2,2],[3,2]]]}}]};
const job=(id,collection=source)=>({tool_id:'vector.'+(id==='simplify'?'simplify_degrees':id),tool_version:'1.0.0',input:{source:{kind:'dataset',id:'s'},...(id==='simplify'?{tolerance_degrees:.1}:{})},collections:{source:collection}});
test('actual GeoLibre WASM simplifies multilines and restores complete user properties',async()=>{
  const actual=await executeWasm(job('simplify'),bytes);
  assert.deepEqual(actual.features[0].geometry.coordinates,[[[1,1],[3,1]],[[2,2],[3,2]]]);
  assert.deepEqual(actual.features[0].properties,source.features[0].properties);assert.equal(actual.features[0].id,'路');assert.equal(actual.metadata.tolerance_degrees,.1);
  assert.equal(actual.metadata.operation,'simplify_degrees');
});
test('actual GeoLibre WASM extracts every line vertex with stable parent identity',async()=>{
  const actual=await executeWasm(job('vertices'),bytes);assert.equal(actual.features.length,5);
  assert.deepEqual(actual.features.map(f=>f.provenance.vertex_index),[0,1,2,3,4]);
  assert.ok(actual.features.every(f=>f.id==='路'&&f.provenance.vertex_count===5));
  assert.deepEqual(actual.features[0].properties,source.features[0].properties);
});
test('new tools accept empty inputs and reject unsafe parameters and unsupported geometry',async()=>{
  for(const id of ['simplify','vertices'])assert.equal((await executeWasm(job(id,{type:'FeatureCollection',features:[]}),bytes)).features.length,0);
  const bad=job('simplify');bad.input.tolerance_degrees=Infinity;assert.throws(()=>prepareOperations(bad));
  const point=job('vertices');point.collections.source=structuredClone(source);point.collections.source.features[0].geometry={type:'Point',coordinates:[1,1]};assert.throws(()=>prepareOperations(point),/线/);
});

test('omitted simplify tolerance uses the shared default, and vertex expansion respects the attribute byte budget',async()=>{
  const defaults=job('simplify');delete defaults.input.tolerance_degrees;
  assert.equal((await executeWasm(defaults,bytes)).metadata.tolerance_degrees,.0001);
  const expanded=job('vertices');expanded.collections.source=structuredClone(source);
  expanded.collections.source.features[0].properties={large:'x'.repeat(300000)};
  expanded.collections.source.features[0].geometry={type:'LineString',coordinates:Array.from({length:40},(_,i)=>[1+i*.01,1])};
  await assert.rejects(executeWasm(expanded,bytes),/8 MiB/);
});
