import test from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {openLayersPng} from '../src/workbench/openLayersExport.mjs';
class Map extends EventEmitter {
 on(...args){return super.on(...args);}un(...args){return super.off(...args);}
 getSize(){return [100,80];}getViewport(){return {querySelectorAll:()=>[]};}
 renderSync(){this.rendered=true;}
}
test('OpenLayers PNG cancellation and timeout release render observers',async()=>{
 const abort=new AbortController(),map=new Map(),result=openLayersPng(map,{signal:abort.signal});abort.abort();await assert.rejects(result,/切换/);assert.equal(map.listenerCount('rendercomplete'),0);
 const expired=new Map();await assert.rejects(openLayersPng(expired,{timeout:5}),/超时/);assert.equal(expired.listenerCount('rendercomplete'),0);
});
test('removed or zero-size map never becomes a successful PNG',async()=>{
 const map=new Map();map.getSize=()=>[0,0];const promise=openLayersPng(map);map.emit('rendercomplete');await assert.rejects(promise,/准备好/);assert.equal(map.listenerCount('rendercomplete'),0);
});
test('one render completion creates one PNG and late renders cannot duplicate image generation',async()=>{
 const original=globalThis.document;let encoded=0,callback;
 globalThis.document={createElement:()=>({getContext:()=>({fillRect(){},setTransform(){}}),toBlob(fn){encoded++;callback=fn;}})};
 try{const map=new Map(),promise=openLayersPng(map);map.emit('rendercomplete');map.emit('rendercomplete');assert.equal(encoded,1);callback(new Blob(['fixture'],{type:'image/png'}));assert.equal((await promise).type,'image/png');assert.equal(map.listenerCount('rendercomplete'),0);}finally{globalThis.document=original;}
});
test('cancel during PNG generation discards late callback',async()=>{
 const original=globalThis.document;let callback;
 globalThis.document={createElement:()=>({getContext:()=>({fillRect(){},setTransform(){}}),toBlob(fn){callback=fn;}})};
 try{const abort=new AbortController(),map=new Map(),promise=openLayersPng(map,{signal:abort.signal});map.emit('rendercomplete');abort.abort();await assert.rejects(promise,/切换/);callback(new Blob(['late'],{type:'image/png'}));assert.equal(map.listenerCount('rendercomplete'),0);}finally{globalThis.document=original;}
});
