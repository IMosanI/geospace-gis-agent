import test from 'node:test';
import assert from 'node:assert/strict';
import {canonicalLongitude,globeCamera,projectCamera,rasterCorners,vectorSpecs,globeStyle} from '../src/workbench/globeLayers.mjs';
import {validateStyleMin} from '@maplibre/maplibre-gl-style-spec';
test('globe camera round trip retains shared ground scale, WGS84 center and orientation',()=>{
 const view={center:[110,28],zoom:9,bearing:35,pitch:40};const camera=globeCamera(view);
 assert.equal(camera.zoom,8);assert.deepEqual(camera.center,view.center);
 const map={getCenter:()=>({lng:110+360*10,lat:28}),getZoom:()=>camera.zoom,getBearing:()=>395,getPitch:()=>40};
 assert.deepEqual(projectCamera(map),view);assert.equal(canonicalLongitude(-540),-180);
 assert.equal(projectCamera({...map,getZoom:()=>99}).zoom,24);
});
test('raster image quadrilateral is ordered NW NE SE SW and rejects invalid extents',()=>{
 assert.deepEqual(rasterCorners([100,20,110,30]),[[100,30],[110,30],[110,20],[100,20]]);
 for(const bounds of [null,[],[100,20,100,30],[100,30,110,20],[100,20,Infinity,30]])assert.throws(()=>rasterCorners(bounds));
});
test('globe styles and shared vector symbology pass the installed MapLibre contract',()=>{
 for(const basemap of ['osm','blank']){
  const style=globeStyle(basemap);assert.equal(style.projection.type,'globe');
  style.sources.gis={type:'geojson',data:{type:'FeatureCollection',features:[]}};
  style.layers.push(...vectorSpecs('gis',{color:'#ff0000',outline:'#121212',width:2,opacity:0.65}));
  assert.deepEqual(validateStyleMin(style).map(error=>error.message),[]);
 }
 assert.equal(Object.keys(globeStyle('blank').sources).length,0);
 assert.equal(globeStyle('osm').sources.osm.tileSize,256);
});
