import test from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'esbuild';
import {fileURLToPath} from 'node:url';
import proj4 from 'proj4';
import {executeSpatialSelection} from '../src/processing/spatial-selection.mjs';
import {selectionGeometryCollection} from '../src/processing/spatial-relations.mjs';
const feature=geometry=>({type:'Feature',id:'duplicate',properties:{name:'kept'},geometry});
const point=(x,y)=>({type:'Point',coordinates:[x,y]});
const line=coordinates=>({type:'LineString',coordinates});
const rect=(w,s,e,n)=>({type:'Polygon',coordinates:[[[w,s],[e,s],[e,n],[w,n],[w,s]]]});
const fc=geometries=>({type:'FeatureCollection',features:geometries.map(feature)});
const run=(target,selecting,relationship='intersects',options={})=>executeSpatialSelection({target:fc(target),selecting:fc(selecting),relationship,...options});
const projection='+proj=utm +zone=50 +datum=WGS84 +units=m +no_defs';
const xy=(x,y)=>proj4(projection,'EPSG:4326',[300000+x,2880000+y]);
const metricPoint=(x,y)=>({type:'Point',coordinates:xy(x,y)});
test('intersections include boundary contacts, respect holes and preserve original duplicate-ID indices',()=>{
 const region=rect(0,0,10,10);region.coordinates.push([[4,4],[6,4],[6,6],[4,6],[4,4]]);
 assert.deepEqual(run([point(1,1),point(0,5),point(5,5),point(4,5),point(20,20)],[region]).indices,[0,1,3]);
 assert.deepEqual(run([line([[-1,1],[11,1]]),line([[4.5,5],[5.5,5]])],[region]).indices,[0]);
});
test('contains and within have explicit input-to-selecting direction and boundary variants',()=>{
 const polygon=rect(0,0,10,10);
 assert.deepEqual(run([polygon],[point(0,5)],'contains').indices,[0]);
 assert.deepEqual(run([polygon],[point(0,5)],'contains_clementini').indices,[]);
 assert.deepEqual(run([point(0,5),point(1,1)],[polygon],'within').indices,[0,1]);
 assert.deepEqual(run([point(0,5),point(1,1)],[polygon],'within_clementini').indices,[1]);
 assert.deepEqual(run([point(1,1)],[polygon],'contains').indices,[]);
});
test('touching, partial overlap and topological equality stay distinct',()=>{
 const a=rect(0,0,2,2);
 assert.deepEqual(run([rect(2,0,4,2),rect(1,0,3,2),rect(.5,.5,1,1)],[a],'touches').indices,[0]);
 assert.deepEqual(run([rect(2,0,4,2),rect(1,0,3,2),rect(.5,.5,1,1),a],[a],'overlaps').indices,[1]);
 const reversed=structuredClone(a);reversed.coordinates[0].reverse();
 assert.deepEqual(run([reversed,rect(0,0,3,2)],[a],'equals').indices,[0]);
});
test('each target must match one selecting feature, rather than an implicit union',()=>{
 const multi={type:'MultiPoint',coordinates:[[1,1],[3,1]]};
 assert.deepEqual(run([multi],[rect(0,0,2,2),rect(2,0,4,2)],'within').indices,[]);
 assert.deepEqual(run([multi],[{type:'MultiPolygon',coordinates:[rect(0,0,2,2).coordinates,rect(2.5,0,4.5,2).coordinates]}],'within').indices,[0]);
});
test('only-selected sources and same-layer self exclusion use original positions, not feature IDs',()=>{
 const geometries=[point(1,1),point(1,1),point(5,5)];
 assert.deepEqual(run(geometries,geometries,'intersects',{selectingIndices:[2]}).indices,[2]);
 assert.deepEqual(run(geometries,geometries,'equals',{selectingIndices:[0],sameLayer:true,excludeSelf:true}).indices,[1]);
 assert.deepEqual(run(geometries,geometries,'equals',{selectingIndices:[0],sameLayer:false,excludeSelf:true}).indices,[0,1]);
 assert.deepEqual(run(geometries,geometries,'equals',{selectingIndices:[]}).indices,[]);
 assert.throws(()=>run(geometries,geometries,'equals',{selectingIndices:[9]}),/索引已失效/);
});
test('null geometries are skipped and excluded from invertible target positions',()=>{
 const result=run([point(1,1),null,point(5,5)],[rect(0,0,2,2),null]);
 assert.deepEqual(result.indices,[0]);assert.deepEqual(result.eligible_indices,[0,2]);assert.equal(result.skipped_target,1);assert.equal(result.skipped_selecting,1);
 assert.deepEqual(run([point(1,1)],[]).indices,[]);assert.deepEqual(run([],[point(1,1)]).eligible_indices,[]);
});
test('metre and kilometre distances include the threshold and count coincident records separately',()=>{
 const targets=[metricPoint(0,0),metricPoint(100,0),metricPoint(100.001,0),metricPoint(0,0)];
 const result=run(targets,[metricPoint(0,0)],'within_distance',{distance:100,unit:'m'});
 assert.deepEqual(result.indices,[0,1,3]);assert.equal(result.calculation_crs,'EPSG:32650');
 assert.deepEqual(run(targets,[metricPoint(0,0)],'within_distance',{distance:.1,unit:'km'}).indices,result.indices);
 assert.deepEqual(run(targets,[metricPoint(0,0)],'within_distance',{distance:0,unit:'m'}).indices,[0,3]);
});
test('distance measures geometry separation rather than centroid or envelope distance',()=>{
 const road={type:'LineString',coordinates:[xy(0,0),xy(100,0)]};
 assert.deepEqual(run([metricPoint(5,10),metricPoint(5,10.01),metricPoint(50,10)],[road],'within_distance',{distance:10,unit:'m'}).indices,[0,2]);
 const area={type:'Polygon',coordinates:[[xy(0,0),xy(100,0),xy(100,100),xy(0,100),xy(0,0)]]};
 assert.deepEqual(run([metricPoint(50,50),metricPoint(120,50)],[area],'within_distance',{distance:20,unit:'m'}).indices,[0,1]);
});
test('common metric projection supports adjacent UTM zones and preserves exact source intersections',()=>{
 const targets=[point(113.9999,26),point(114.0001,26)];
 assert.deepEqual(run(targets,[point(114,26)],'within_distance',{distance:11,unit:'m'}).indices,[0,1]);
 assert.deepEqual(run([point(115,26)],[line([[114,26],[116,26]])],'within_distance',{distance:0,unit:'m'}).indices,[0]);
});
test('unsupported distance extents, invalid geometry, CRS, units and budgets fail before returning results',()=>{
 for(const options of [{distance:-1,unit:'m'},{distance:NaN,unit:'m'},{distance:1,unit:'degrees'},{distance:1001,unit:'km'}])assert.throws(()=>run([point(1,1)],[point(1,1)],'within_distance',options));
 for(const selecting of [point(20,1),point(1,-1),point(1,85)])assert.throws(()=>run([point(1,1)],[selecting],'within_distance',{distance:1,unit:'m'}),/范围|距离选取/);
 const invalid={type:'Polygon',coordinates:[[[0,0],[2,2],[2,0],[0,2],[0,0]]]};assert.throws(()=>run([point(1,1),invalid],[point(1,1)]),/拓扑无效/);
 assert.throws(()=>run([line([[179,1],[-179,1]])],[point(1,1)]),/日期变更线/);
 assert.throws(()=>run(Array(10001).fill(point(1,1)),[point(1,1)]),/10000/);
 const target={...fc([point(1,1)]),crs:{type:'name',properties:{name:'EPSG:3857'}}};assert.throws(()=>executeSpatialSelection({target,selecting:fc([point(1,1)]),relationship:'intersects'}),/WGS84/);
});
test('spatial index matches an independent point-in-rectangle calculation and inputs remain untouched',()=>{
 const points=Array.from({length:100},(_,i)=>point(i%10,Math.floor(i/10))),regions=[rect(.5,.5,3.5,4.5),rect(7,7,9,9)];
 const expected=points.flatMap((p,i)=>regions.some(r=>{const a=r.coordinates[0][0],b=r.coordinates[0][2];return p.coordinates[0]>=a[0]&&p.coordinates[0]<=b[0]&&p.coordinates[1]>=a[1]&&p.coordinates[1]<=b[1];})?[i]:[]);
 const snapshot=JSON.stringify({points,regions});assert.deepEqual(run(points,regions,'within').indices,expected);assert.equal(JSON.stringify({points,regions}),snapshot);
 const target=fc(points),stripped=selectionGeometryCollection(target);assert.equal(stripped.features[0].properties,null);assert.equal(stripped.features.length,100);assert.equal(target.features[0].properties.name,'kept');
});
test('actual bundled browser Worker dispatches spatial selection and returns geometry validation errors',async()=>{
 const worker=await build({entryPoints:[fileURLToPath(new URL('../src/processing/worker.mjs',import.meta.url))],bundle:true,write:false,format:'iife',platform:'browser',target:'es2022'});
 const responses=[],self={postMessage:message=>responses.push(message)};new Function('self',worker.outputFiles[0].text)(self);
 self.onmessage({data:{kind:'spatial-selection',target:fc([point(1,1)]),selecting:fc([rect(0,0,2,2)]),relationship:'within'}});assert.deepEqual(responses[0].result.indices,[0]);
 self.onmessage({data:{kind:'spatial-selection',target:fc([point(1,1)]),selecting:fc([]),relationship:'invalid'}});assert.match(responses[1].error,/空间关系/);
});
