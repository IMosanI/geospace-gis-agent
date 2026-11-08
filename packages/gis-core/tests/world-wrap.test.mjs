import test from 'node:test';
import assert from 'node:assert/strict';
import {get, transform} from 'ol/proj.js';
import View from 'ol/View.js';
import {normalizeProjectedCoordinate,coordinateInformation,registerProjection} from '../src/workbench/mapProjection.mjs';

for (const code of ['EPSG:3857','EPSG:4326']) {
 test(code+' world copies identify the same canonical XY and WGS84 position',()=>{
  const projection=get(code),canonical=transform([123.25,30.125],'EPSG:4326',projection),extent=projection.getExtent(),width=extent[2]-extent[0];
  const original=canonical.slice(),expected=coordinateInformation(canonical,projection);
  for(const world of [-100,-2,-1,0,1,2,100]) {
   const copy=[canonical[0]+world*width,canonical[1]],unchanged=copy.slice();
   const normalized=normalizeProjectedCoordinate(copy,projection);
   assert.ok(Math.abs(normalized[0]-canonical[0])<1e-5);
   assert.equal(normalized[1],canonical[1]);
   assert.deepEqual(copy,unchanged);
   assert.deepEqual(coordinateInformation(copy,projection),expected);
  }
  assert.deepEqual(canonical,original);
  assert.equal(expected['WGS84 经度'],123.25);assert.equal(expected['WGS84 纬度'],30.125);
 });
 test(code+' center normalization preserves subsequent drag increments at seam',()=>{
  const projection=get(code),extent=projection.getExtent(),width=extent[2]-extent[0];
  const view=new View({projection,center:[extent[2]-width/100,0],resolution:width/1000});
  let normalizing=false;
  view.on('change:center',()=>{if(normalizing)return;const current=view.getCenter(),canonical=normalizeProjectedCoordinate(current,projection);if(Math.abs(canonical[0]-current[0])>1e-7){normalizing=true;view.setCenter(canonical);normalizing=false;}});
  view.beginInteraction();view.adjustCenterInternal([width/50,0]);
  assert.ok(Math.abs(view.getCenter()[0]-(extent[0]+width/100))<1e-5);
  view.adjustCenterInternal([width/100,0]);
  assert.ok(Math.abs(view.getCenter()[0]-(extent[0]+width/50))<1e-5);
  view.endInteraction();
 });
}
test('regional projection preserves real XY without world wrapping',()=>{
 const projection=registerProjection({code:'EPSG:32648',proj4:'+proj=utm +zone=48 +datum=WGS84 +units=m +no_defs',area:[102,0,108,84]});
 assert.equal(projection.canWrapX(),false);
 const coordinate=transform([105,30],'EPSG:4326',projection),extent=projection.getExtent(),width=extent[2]-extent[0];
 const outside=[coordinate[0]+3*width,coordinate[1]];
 assert.deepEqual(normalizeProjectedCoordinate(outside,projection),outside);
 const info=coordinateInformation(coordinate,projection);assert.equal(info['投影坐标 X'],500000);assert.equal(info['WGS84 经度'],105);
});
test('seam has one canonical representation and invalid coordinates fail explicitly',()=>{
 const projection=get('EPSG:4326');
 assert.deepEqual(normalizeProjectedCoordinate([180,35],projection),[-180,35]);
 assert.deepEqual(coordinateInformation([-540,35],projection),coordinateInformation([180,35],projection));
 for(const value of [null,[],[Infinity,0],[0,NaN]])assert.throws(()=>normalizeProjectedCoordinate(value,projection));
});
