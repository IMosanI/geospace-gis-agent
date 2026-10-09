import test from 'node:test';
import assert from 'node:assert/strict';
import {registerProjection,displayCenter,geographicCenter} from '../src/workbench/mapProjection.mjs';
const utm={code:'EPSG:32648',proj4:'+proj=utm +zone=48 +datum=WGS84 +units=m +no_defs',area:[102,0,108,84]};
test('blank-map projection is a real UTM transform rather than a renamed coordinate label',()=>{
 const projection=registerProjection(utm),point=displayCenter([105,30],projection);
 assert.ok(Math.abs(point[0]-500000)<.001);assert.ok(point[1]>3300000&&point[1]<3400000);
 const roundtrip=geographicCenter(point,projection);assert.ok(Math.abs(roundtrip[0]-105)<1e-8&&Math.abs(roundtrip[1]-30)<1e-8);
 assert.equal(projection.getUnits(),'m');
});
test('WGS84 geographic view has degree geometry and preserves coordinates',()=>{
 const projection=registerProjection({code:'EPSG:4490',proj4:'+proj=longlat +ellps=GRS80 +no_defs',area:[73.62,16.7,134.77,53.56]});
 const coordinate=displayCenter([104,30],projection);assert.ok(Math.abs(coordinate[0]-104)<1e-7);assert.ok(Math.abs(coordinate[1]-30)<1e-7);
});
test('malformed definitions cannot inject remote CRS lookups or silently become Mercator',()=>{
 for(const info of [null,{}, {code:'https://example.org',proj4:'x'},{code:'EPSG:32648'}])assert.throws(()=>registerProjection(info));
});
