import test from 'node:test';
import assert from 'node:assert/strict';
import {GLOBE_PROJECTION_TYPE,blankGlobeColors,canonicalLongitude,globeCamera,projectCamera,rasterCorners,vectorSpecs,extrusionExpressions,globeStyle} from '../src/workbench/globeLayers.mjs';
import {graduatedModel} from '../src/workbench/vectorClassification.mjs';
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
test('globe styles and shared vector symbology (including 3D extrusion) pass the installed MapLibre contract',()=>{
 const fc={type:'FeatureCollection',features:[{type:'Feature',properties:{floors:4,base_m:10},geometry:{type:'Point',coordinates:[0,0]}}]};
 const model=graduatedModel(fc,{field:'floors',method:'equal_interval',classes:2,palette:'blues',missing_color:'#8b929c'});
 const extrusions=[
  null,
  {enabled:true,mode:'upward',height_mode:'constant',height:60,base_mode:'constant',base:10,use_scene_base:true,vertical_gradient:true},
  {enabled:true,mode:'to_top',height_mode:'field',height_field:'floors',height_scale:3.5,base_mode:'field',base_field:'base_m',base_scale:1,use_scene_base:false,vertical_gradient:false},
  {enabled:true,mode:'curtain',height_mode:'field',height_field:'floors',height_scale:3,base_mode:'constant',base:0,use_scene_base:true,vertical_gradient:true},
 ];
 for(const basemap of ['osm','blank','satellite']){
  for(const projection of ['globe','mercator']){
   for(const extrusion of extrusions){
    const style=globeStyle(basemap,{projection});
    if(projection==='mercator')assert.equal(style.projection.type,'mercator');
    else assert.deepEqual(style.projection.type,GLOBE_PROJECTION_TYPE);
    if(projection==='mercator')assert.equal(style.sky,undefined);else assert.ok(style.sky);
    style.sources.gis={type:'geojson',data:fc};
    const specs=vectorSpecs('gis',{color:'#ff0000',outline:'#121212',width:2,opacity:0.65,extrusion},model,{vertical_exaggeration:2.5,elevation_base:100});
    assert.deepEqual(specs.map(s=>s.type),['fill','line','circle','fill-extrusion']);
    assert.equal(specs[0].layout.visibility,extrusion?'none':'visible');
    assert.equal(specs[3].layout.visibility,extrusion?'visible':'none');
    style.layers.push(...specs);
    assert.deepEqual(validateStyleMin(style).map(error=>error.message),[]);
   }
  }
 }
 const curtainExpr=extrusionExpressions({enabled:true,mode:'curtain',height_mode:'constant',height:120,use_scene_base:true},{vertical_exaggeration:2,elevation_base:50});
 assert.equal(curtainExpr.base,0);
 assert.deepEqual(curtainExpr.height,['*',['max',0,['-',120,50]],2]);
 const blankStyle=globeStyle('blank');
 assert.deepEqual(Object.keys(blankStyle.sources),['world-borders']);
 const borderSrc=blankStyle.sources['world-borders'];
 assert.equal(borderSrc.type,'geojson');
 assert.equal(borderSrc.tiles,undefined);
 assert.ok(borderSrc.data.features.some(f=>f.properties.kind==='coastline'));
 assert.ok(borderSrc.data.features.some(f=>f.properties.kind==='border'));
 const lightBlank=globeStyle('blank',{projection:'globe',theme:'light'});
 const darkBlank=globeStyle('blank',{projection:'globe',theme:'dark'});
 assert.deepEqual(blankGlobeColors('light'),{ground:'#f8fafc',coastline:'#94a3b8',border:'#475569'});
 assert.deepEqual(blankGlobeColors('dark'),{ground:'#0b1526',coastline:'#4b729c',border:'#7dd3fc'});
 assert.equal(lightBlank.layers.find(l=>l.id==='ground').paint['background-color'],'#f8fafc');
 assert.equal(darkBlank.layers.find(l=>l.id==='ground').paint['background-color'],'#0b1526');
 assert.equal(validateStyleMin(lightBlank).length,0);
 assert.equal(validateStyleMin(darkBlank).length,0);
 assert.equal(globeStyle('osm').sources.osm.tileSize,256);
 assert.equal(globeStyle('satellite').sources.satellite.tileSize,256);
 assert.match(globeStyle('satellite').sources.satellite.tiles[0],/World_Imagery/);
});
