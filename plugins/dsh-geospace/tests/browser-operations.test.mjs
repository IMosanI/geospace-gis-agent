import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import GeoJSONReader from 'jsts/org/locationtech/jts/io/GeoJSONReader.js';
import DiscreteHausdorffDistance from 'jsts/org/locationtech/jts/algorithm/distance/DiscreteHausdorffDistance.js';
import {executeOperations,prepareOperations} from '../src/processing/operations.mjs';
import {executeWasm} from '../src/processing/wasm.mjs';
import {contractFor} from '../src/processing/contract.mjs';
const fixtures=JSON.parse(await readFile(new URL('./fixtures/browser-operations-golden.json',import.meta.url))).cases;
const wasmBytes=await readFile(new URL('../node_modules/geolibre-wasm/geolibre-cli.wasm',import.meta.url));
const reader=new GeoJSONReader();
const jobFor=c=>({tool_id:c.tool_id,tool_version:'1.0.0',input:{source:{kind:'dataset',id:'source'},...(c.mask?{mask:{kind:'dataset',id:'mask'}}:{})},collections:{source:c.source,...(c.mask?{mask:c.mask}:{})}});
for(const fixture of fixtures)test('real browser engine agrees with GEOS: '+fixture.name,async()=>{
  const job=jobFor(fixture),engine=contractFor({id:job.tool_id,version:job.tool_version});
  const actual=engine.id==='browser-geolibre'?await executeWasm(job,wasmBytes):executeOperations(job);
  assert.deepEqual(actual.metadata,fixture.expected.metadata);
  assert.equal(actual.features.length,fixture.expected.features.length);
  const remaining=[...fixture.expected.features];
  for(const feature of actual.features){
    const geometry=reader.read(feature.geometry);
    const index=remaining.findIndex(expected=>expected.id===feature.id&&JSON.stringify(expected.provenance)===JSON.stringify(feature.provenance)&&DiscreteHausdorffDistance.distance(geometry,reader.read(expected.geometry))<1e-8);
    assert.ok(index>=0,fixture.name+' coordinates/provenance');
    const expected=remaining.splice(index,1)[0];
    assert.deepEqual(feature.properties,expected.properties);
    assert.ok(Math.abs(geometry.getArea()-reader.read(expected.geometry).getArea())<1e-8,fixture.name+' holes/area');
  }
});
test('strict browser contracts reject arbitrary parameters, stale versions and 3D',()=>{
  const job=jobFor(fixtures.find(c=>c.source.features.length));
  for(const mutate of [v=>v.tool_version='future',v=>v.input.command='anything',v=>v.collections.extra=v.collections.source,v=>v.input.source.id='',v=>v.collections.source.features[0].properties.n=Infinity]){
    const next=structuredClone(job);mutate(next);assert.throws(()=>prepareOperations(next));
  }
  const c={type:'FeatureCollection',features:[{type:'Feature',properties:null,geometry:{type:'Point',coordinates:[1,1,12]}}]};
  assert.throws(()=>prepareOperations({tool_id:'vector.centroid',tool_version:'1.0.0',input:{source:{kind:'dataset',id:'d'}},collections:{source:c}}),/二维/);
});
test('WASM does not fabricate polygons for points or collinear hull inputs',()=>{
  for(const coords of [[[1,1]],[[0,0],[1,1],[2,2]]]){
    const collection={type:'FeatureCollection',features:coords.map(coordinates=>({type:'Feature',properties:null,geometry:{type:'Point',coordinates}}))};
    assert.throws(()=>prepareOperations({tool_id:'vector.convex_hull',tool_version:'1.0.0',input:{source:{kind:'dataset',id:'d'}},collections:{source:collection}}),/不共线/);
  }
});
