import test from 'node:test';
import assert from 'node:assert/strict';
import {splitElevated,worldPosition,offsetMatrix,hitElevated} from '../src/workbench/elevatedGeometry.mjs';
import {activeTerrain,tileSource,loadTerrainTile,demElevationStats} from '../src/workbench/globeTerrain.mjs';
import {validateCall} from '../src/gateway.mjs';

const feature=geometry=>({type:'Feature',properties:{},geometry});
const collection=(...geometries)=>({type:'FeatureCollection',features:geometries.map(feature)});
const R=6371008.8;

test('local frames preserve vertex heights in metres in globe and conformal Mercator space',()=>{
  for(const [x,y,h] of [[114,26,170],[0,0,0],[-70,80,-400]]){
    const [mx,my,mz,sx,sy,sz]=worldPosition([x,y,h]);
    assert.ok(Math.abs((Math.hypot(sx,sy,sz)-1)*R-h)<1e-7);
    assert.ok(Math.abs(mz*2*Math.PI*R*Math.cos(y*Math.PI/180)-h)<1e-8);
    assert.ok(mx>=0&&mx<=1&&my>=0&&my<=1);
  }
  const line=[[114,26,-30],[114,26,0],[114,26,150]];
  const data=collection({type:'Point',coordinates:[114.1,26.1]},{type:'LineString',coordinates:line},
    {type:'MultiPoint',coordinates:[[114,26],[114,26,150]]});
  const before=structuredClone(data),mesh=splitElevated(data);
  assert.deepEqual(data,before);
  assert.deepEqual(mesh.ground.features.map(f=>f.geometry?.type),['Point',undefined,'MultiPoint']);
  assert.deepEqual(mesh.ground.features[2].geometry.coordinates,[[114,26]]);
  assert.deepEqual(mesh.runs.map(r=>[r.mode,r.index,r.count]),[['LINE_STRIP',1,3],['POINTS',2,1]]);
  for(let i=0;i<3;i++){
    const z=mesh.origin[2]+mesh.vertices[i*6+2];
    assert.ok(Math.abs(z*2*Math.PI*R*Math.cos(26*Math.PI/180)-line[i][2])<.0001);
  }
});

test('faces keep individual heights, holes and vertical planes',()=>{
  const outer=[[0,0,1],[.006,0,2],[.006,.006,3],[0,.006,2],[0,0,1]];
  const hole=[[.002,.002,1],[.002,.004,1],[.004,.004,2],[.004,.002,2],[.002,.002,1]];
  const wall=[[0,0,0],[0,.002,0],[0,.002,30],[0,0,30],[0,0,0]];
  const mesh=splitElevated(collection({type:'MultiPolygon',coordinates:[[outer,hole],[wall]]}));
  const fills=mesh.runs.filter(r=>r.mode==='TRIANGLES');
  assert.deepEqual(fills.map(r=>r.count),[24,6]);
  let area=0;
  for(let i=0;i<fills[0].count;i+=3){
    const [a,b,c]=[i,i+1,i+2].map(j=>mesh.vertices.slice(j*6,j*6+2));
    area+=Math.abs((b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1]))/2;
  }
  assert.ok(Math.abs(area*360**2-(.006**2-.002**2))<1e-10);
});

test('picking uses the displayed height, retains original index and ignores clipped vertices',()=>{
  const id=Float64Array.from([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]);
  assert.deepEqual([...offsetMatrix(id,[2,3,4],0).slice(12)],[2,3,4,1]);
  const tilt=id.slice();tilt[9]=1;
  const mesh={vertices:new Float32Array([0,0,.5,0,0,0]),runs:[{mode:'POINTS',index:7,first:0,count:1}]};
  const frame={flat:tilt,globe:id,mix:0,width:200,height:200};
  assert.equal(hitElevated(mesh,frame,{x:100,y:100},{point_radius:4}),null);
  assert.equal(hitElevated(mesh,frame,{x:100,y:50},{point_radius:4}).index,7);
  mesh.vertices[2]=2;assert.equal(hitElevated(mesh,frame,{x:100,y:-100},{point_radius:4}),null);
});

test('DEM source follows project, raster identity, visibility and explicit terrain choice',async()=>{
  const rasters=['Sentinel RGB','NDVI','DEM 1','海拔'].map((name,i)=>({id:'layer'+i,name,visible:true}));
  const contents=Object.fromEntries(rasters.map((l,i)=>[l.id,{kind:'raster',descriptor:{id:'raster'+i,count:i?1:3,width:512,bounds:[10,20,11,21]}}]));
  assert.equal(activeTerrain(rasters,contents).id,'layer2');
  assert.equal(activeTerrain(rasters,contents,'layer3').id,'layer3');
  assert.equal(activeTerrain(rasters,contents,'none'),undefined);
  rasters[2].visible=false;assert.equal(activeTerrain(rasters,contents,'layer2'),undefined);
  const spec=tileSource('project',rasters[3],contents.layer3);
  assert.equal(spec.encoding,'terrarium');
  const signal=new AbortController(),url=spec.tiles[0].replace('{z}','2').replace('{x}','1').replace('{y}','3');
  const response=await loadTerrainTile({url},signal,async(method,path,body,s)=>{
    assert.equal(validateCall({method,path}).path,'/v1/projects/project/layers/layer3/terrain/raster3/2/1/3.png');
    assert.equal(s,signal.signal);return {data:btoa('abc')};
  });
  assert.deepEqual([...new Uint8Array(response.data)],[97,98,99]);
});

test('display exaggeration scales Z about sea level in both projections without accumulating or changing geometry',()=>{
  const heights=[-30,0,150];
  const coords=heights.map((z,i)=>[114+i*.0001,26,z]);
  const data=collection({type:'Point',coordinates:coords[0]},
    {type:'LineString',coordinates:coords},{type:'Polygon',coordinates:[[...coords,coords[0]]]});
  const original=structuredClone(data),mesh=splitElevated(data,3);
  const runs=mesh.runs,vertices=mesh.vertices;
  for(const factor of [3,5,1,3]){
    mesh.updateHeights(factor);
    assert.equal(mesh.updateHeights(factor),false);
    assert.equal(mesh.runs,runs);assert.equal(mesh.vertices,vertices);
    for(let i=0;i<3;i++){
      const start=(mesh.runs[1].first+i)*6;
      const x=mesh.origin[0]+vertices[start];
      assert.ok(Math.abs(x-worldPosition(coords[i])[0])<1e-9);
      const flatAltitude=(mesh.origin[2]+vertices[start+2])*2*Math.PI*R*Math.cos(26*Math.PI/180);
      const sphere=[3,4,5].map(j=>mesh.origin[j]+vertices[start+j]);
      assert.ok(Math.abs(flatAltitude-heights[i]*factor)<.001);
      assert.ok(Math.abs((Math.hypot(...sphere)-1)*R-heights[i]*factor)<.001);
    }
  }
  assert.deepEqual(data,original);
});

test('reference base plane, clamping, degenerate ring fallback, 3D Z extrusion and DEM stats work reliably',async()=>{
  // Reference base plane shifts Z without changing original coordinates, and clampBase floors values below base.
  const [,,mz,sx,sy,sz]=worldPosition([114,26,80],2,100,true);
  assert.equal(mz,0);
  assert.ok(Math.abs((Math.hypot(sx,sy,sz)-1)*R)<1e-7);

  // Collinear/flat degenerate horizontal ring falls back safely to XY plane instead of collapsing.
  const tiny=[[114,26,10],[114.00001,26,10],[114.00001,26.00001,10],[114,26.00001,10],[114,26,10]];
  const polyMesh=splitElevated(collection({type:'Polygon',coordinates:[tiny]}),{
    factor:1,base:0,extrusion:{enabled:true,mode:'upward',height_mode:'constant',height:40,base_mode:'constant',base:0}
  });
  const wallRuns=polyMesh.runs.filter(r=>r.mode==='TRIANGLES');
  assert.equal(wallRuns.length,3); // floor, roof, walls
  assert.ok(polyMesh.shading.length===polyMesh.vertices.length/6*4);

  // 3D LineStringZ curtain extrusion generates curtain triangles + top LINE_STRIP and picks cleanly.
  const lineMesh=splitElevated(collection({type:'LineString',coordinates:[[114,26,150],[114.01,26,200]]}),{
    factor:1,base:50,extrusion:{enabled:true,mode:'curtain',base_mode:'constant',base:0,use_scene_base:true}
  });
  assert.deepEqual(lineMesh.runs.map(r=>[r.mode,r.curtain]),[['TRIANGLES',true],['LINE_STRIP',false]]);

  // tileSource + loadTerrainTile preserve base and clamp query params; demElevationStats converts ft to m.
  const demLayer={id:'l1',name:'DEM',visible:true};
  const demContent={kind:'raster',descriptor:{id:'r1',count:1,width:512,bounds:[10,20,11,21],bands:[{unit:'ft',scale:2,offset:-10,minimum:100,mean:200,maximum:300}]}};
  const stats=demElevationStats(demContent);
  assert.deepEqual(stats,{min:57.9,mean:118.9,max:179.8});
  const spec=tileSource('proj',demLayer,demContent,{base:120.5,clamp:true});
  assert.match(spec.tiles[0],/\?base=120\.5&clamp=1$/);
  const res=await loadTerrainTile({url:spec.tiles[0].replace('{z}','2').replace('{x}','1').replace('{y}','1')},new AbortController(),async(m,p)=>{
    assert.equal(validateCall({method:m,path:p}).path,'/v1/projects/proj/layers/l1/terrain/r1/2/1/1.png?base=120.5&clamp=1');
    return {data:btoa('ok')};
  });
  assert.equal(res.data.byteLength,2);
});
