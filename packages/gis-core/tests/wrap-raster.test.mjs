import test from 'node:test';
import assert from 'node:assert/strict';
import {get} from 'ol/proj.js';
import {rasterWorldCopies} from '../src/workbench/wrapRaster.mjs';

test('date-line viewport contains canonical and neighbouring small raster copies', () => {
 const copies = rasterWorldCopies([170,-20,195,20],[-179,-10,-170,10],get('EPSG:4326'));
 assert.deepEqual(copies.map(copy=>copy.world),[1]);
 assert.deepEqual(copies[0].extent,[181,-10,190,10]);
 assert.deepEqual(rasterWorldCopies([-195,-20,-170,20],[170,-10,179,10],get('EPSG:4326')).map(copy=>copy.world),[-1]);
});
test('viewport covering both sides of a world selects all intersecting image copies', () => {
 assert.deepEqual(rasterWorldCopies([-200,-20,200,20],[-179,-10,-170,10],get('EPSG:4326')).map(copy=>copy.world),[0,1]);
 const projection=get('EPSG:3857'),width=projection.getExtent()[2]-projection.getExtent()[0];
 assert.equal(rasterWorldCopies([width-10,-20,width+20,20],[0,-10,10,10],projection)[0].offset,width);
});
test('regional, malformed, and vertically disjoint extents do not create world copies', () => {
 const regional={canWrapX:()=>false,getExtent:()=>[0,0,100,100]};
 assert.deepEqual(rasterWorldCopies([110,0,120,10],[0,0,10,10],regional),[]);
 assert.deepEqual(rasterWorldCopies([0,0,20,20],[0,0,10,10],regional).map(copy=>copy.world),[0]);
 assert.deepEqual(rasterWorldCopies([0,30,20,40],[0,0,10,10],get('EPSG:4326')),[]);
 assert.deepEqual(rasterWorldCopies([NaN,0,20,20],[0,0,10,10],get('EPSG:4326')),[]);
});
test('extreme zoom remains bounded around the closest visible worlds', () => {
 const copies=rasterWorldCopies([-36000,-20,36000,20],[-10,-10,10,10],get('EPSG:4326'));
 assert.equal(copies.length,9);assert.deepEqual(copies.map(copy=>copy.world),[-4,-3,-2,-1,0,1,2,3,4]);
 assert.equal(rasterWorldCopies([-36000,-20,36000,20],[-10,-10,10,10],get('EPSG:4326'),Infinity).length,9);
});
