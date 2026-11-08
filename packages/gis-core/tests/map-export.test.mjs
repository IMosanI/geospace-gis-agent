import test from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {waitForMapIdle,mapPng,mapFilename} from '../src/workbench/mapExport.mjs';
class Map extends EventEmitter {
 loaded(){return this.complete===true;}
 isMoving(){return this.moving===true;}
 triggerRepaint(){this.repainted=true;}
 getCanvas(){return {width:100,height:100,toBlob:(callback,type)=>callback(new Blob(['synthetic'],{type}))};}
}
test('map export waits for idle and cleans every listener',async()=>{
 const map=new Map();const waiting=waitForMapIdle(map);assert.ok(map.repainted);map.emit('idle');await waiting;
 assert.equal(map.listenerCount('idle'),0);assert.equal(map.listenerCount('error'),0);
});
test('loaded map can export immediately but moving map still waits',async()=>{
 const map=new Map();map.complete=true;assert.equal((await mapPng(map)).type,'image/png');
 map.moving=true;const waiting=waitForMapIdle(map);assert.equal(map.listenerCount('idle'),1);map.emit('idle');await waiting;
});
test('map errors, timeouts and aborts never leave a pending observer',async()=>{
 const failed=new Map(),f=waitForMapIdle(failed);failed.emit('error',{});await assert.rejects(f,/地图资源/);
 const expired=new Map();await assert.rejects(waitForMapIdle(expired,{timeout:5}),/超时/);assert.equal(expired.listenerCount('idle'),0);
 const abort=new AbortController(),map=new Map(),waiting=waitForMapIdle(map,{signal:abort.signal});abort.abort();await assert.rejects(waiting,/切换/);assert.equal(map.listenerCount('error'),0);
});
test('abort during image generation discards a late callback and protects a removed map',async()=>{
 const controller=new AbortController(),map=new Map();map.complete=true;let callback;
 map.getCanvas=()=>({width:100,height:100,toBlob:fn=>{callback=fn;}});
 const result=mapPng(map,{signal:controller.signal});await Promise.resolve();await Promise.resolve();controller.abort();await assert.rejects(result,/切换/);
 callback(new Blob(['late'],{type:'image/png'}));
});
test('canvas security errors and null output are explicit failures',async()=>{
 for(const toBlob of [()=>{throw new Error('tainted');},callback=>callback(null)]){
  const map=new Map();map.complete=true;map.getCanvas=()=>({width:10,height:10,toBlob});await assert.rejects(mapPng(map),/跨域/);
 }
 const map=new Map();map.complete=true;map.getCanvas=()=>({width:0,height:0});await assert.rejects(mapPng(map),/准备好/);
});
test('export filename is a download name rather than a filesystem path',()=>{
 assert.equal(mapFilename('城市地图'),'城市地图.png');assert.equal(mapFilename('a/b:c'),'a_b_c.png');assert.equal(mapFilename(''),'GIS地图.png');
});
