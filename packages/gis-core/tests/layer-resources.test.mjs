import test from 'node:test';
import assert from 'node:assert/strict';
import {layerContentKey,loadLayerContents} from '../src/workbench/layerResources.mjs';
import {validateCall} from '../src/gateway.mjs';
const layer=(id,resourceId=id)=>({id,resource:{kind:'dataset',id:resourceId,version:'same-bytes'},style:{}});

test('missing layers are evicted while healthy content remains available and stable',async()=>{
 const a=layer('a'),b=layer('b'),oldA={geojson:{old:true}},oldB={geojson:{healthy:true}};
 const result=await loadLayerContents({layers:[a,b]},[{layer_id:'a',status:'missing'}],{a:oldA,b:oldB},{a:layerContentKey(a),b:layerContentKey(b)},()=>{throw new Error('must not fetch cached or missing');});
 assert.deepEqual(Object.keys(result.contents),['b']);assert.equal(result.contents.b,oldB);assert.equal(result.unavailable.a.status,'missing');
 const calls=[];
 const recovered=await loadLayerContents({layers:[layer('a','replacement'),b]},[],{b:oldB},{b:layerContentKey(b)},async item=>{calls.push(item.resource.id);return {new:true};});
 assert.deepEqual(calls,['replacement']);assert.equal(recovered.contents.b,oldB);assert.ok(recovered.contents.a.new);
});
test('identical bytes with a new resource ID reload content URLs and isolated failures do not block other layers',async()=>{
 const a=layer('a'),b=layer('b'),replacement=layer('a','new-id'),calls=[];
 const loaded=await loadLayerContents({layers:[replacement,b]},[],{a:{old:true}},{a:layerContentKey(a)},async item=>{calls.push(item.id);if(item.id==='b')throw Object.assign(new Error('gone'),{status:404});return {url:'/new-id'};});
 assert.deepEqual(calls,['a','b']);assert.equal(loaded.contents.a.url,'/new-id');assert.equal(loaded.unavailable.b.status,'missing');
});
test('gateway exposes exact recovery operations and rejects arbitrary paths and query parameters',()=>{
 assert.doesNotThrow(()=>validateCall({path:'/v1/projects/p/resource-status'}));
 assert.doesNotThrow(()=>validateCall({method:'POST',path:'/v1/projects/p/layers/l/rebind',body:{}}));
 for(const path of ['/v1/projects/p/layers/l/rebind?path=/tmp','/v1/projects/p/rebind','/v1/projects/p/resource-status?url=x'])assert.throws(()=>validateCall({method:'POST',path,body:{}}));
});

test('raster preview identity comes from the loaded content, with a fallback for an older GIS service', async()=>{
 const item={...layer('raster'),style:{raster:{mode:'single',band:1}}};
 const path='/v1/projects/p/layers/raster/preview.png', token='a'.repeat(64);
 const saved={mode:'single',band:2};
 const loaded=await loadLayerContents({layers:[item]},[],{},{},async()=>({
   kind:'raster',preview_url:path,preview_raster_style:saved,preview_style_version:token,
 }));
 assert.equal(loaded.contents.raster.preview_url,path+'?style='+token);
 assert.deepEqual(loaded.contents.raster.preview_raster_style,saved);
 const legacy=await loadLayerContents({layers:[item]},[],{},{},async()=>({kind:'raster',preview_url:path}));
 assert.equal(legacy.contents.raster.preview_url,path);
 assert.deepEqual(legacy.contents.raster.preview_raster_style,item.style.raster);
});
