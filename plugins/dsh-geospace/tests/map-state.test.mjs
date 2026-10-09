import test from 'node:test';
import assert from 'node:assert/strict';
import {MapSyncGate,createFitController} from '../src/workbench/mapState.mjs';
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
test('export waits for slow raster synchronization even when the renderer is already idle',async()=>{
 const gate=new MapSyncGate(),raster=deferred();gate.run(raster.promise);gate.markReady();let rendered=false;
 const exportResult=gate.wait().then(()=>{rendered=true;});await Promise.resolve();assert.equal(rendered,false);
 raster.resolve();await exportResult;assert.equal(rendered,true);
});
test('export requested before map load waits for readiness and its resource generation',async()=>{
 const gate=new MapSyncGate();let done=false;const pending=gate.wait().then(()=>{done=true;});await Promise.resolve();assert.equal(done,false);
 const raster=deferred();gate.run(raster.promise);gate.markReady();await Promise.resolve();assert.equal(done,false);raster.resolve();await pending;
});
test('new generation supersedes a stale raster request and its failure',async()=>{
 const gate=new MapSyncGate(),old=deferred(),next=deferred();gate.run(old.promise);gate.markReady();let done=false;
 const waiting=gate.wait().then(()=>{done=true;});await Promise.resolve();gate.run(next.promise);old.reject(new Error('old preview'));
 await Promise.resolve();await Promise.resolve();assert.equal(done,false);next.resolve();assert.equal(await waiting,undefined);
});
test('failed visible-layer preview prevents a partial export',async()=>{
 const gate=new MapSyncGate();gate.run(Promise.reject(new Error('预览失败')));gate.markReady();await assert.rejects(gate.wait(),/预览失败/);
});
test('abort and timeout release an export waiting for map resources',async()=>{
 const gate=new MapSyncGate(),controller=new AbortController();gate.run(new Promise(()=>{}));gate.markReady();const waiting=gate.wait({signal:controller.signal});controller.abort();await assert.rejects(waiting,/切换/);
 const notReady=new MapSyncGate();await assert.rejects(notReady.wait({timeout:5}),/超时/);notReady.close();await assert.rejects(notReady.wait(),/关闭/);
});
test('locate then pan then basemap replacement does not reapply a consumed location',()=>{
 const controller=createFitController();let center=[0,0],count=0;const fit=bounds=>{center=bounds;count++;};
 controller.fit('layer',[1,2],true,fit);center=[5,6];controller.fit('layer',[1,2],true,fit);
 assert.deepEqual(center,[5,6]);assert.equal(count,1);
 controller.fit(null,null,true,fit);controller.fit('layer',[1,2],true,fit);assert.equal(count,2);
});
test('a location request is preserved while map or resource metadata is not ready',()=>{
 const controller=createFitController();let count=0;
 controller.fit('layer',[1,2],false,()=>count++);controller.fit('layer',null,true,()=>count++);controller.fit('layer',[1,2],true,()=>count++);assert.equal(count,1);
});

test('a finished latest generation wakes export even when the obsolete request never completes',async()=>{
 const gate=new MapSyncGate();gate.run(new Promise(()=>{}));gate.markReady();
 const pending=gate.wait({timeout:100});await Promise.resolve();await Promise.resolve();
 gate.run(Promise.resolve());assert.equal(await pending,2);
});
test('closing the map immediately releases a wait on an unresponsive resource',async()=>{
 const gate=new MapSyncGate();gate.run(new Promise(()=>{}));gate.markReady();
 const pending=gate.wait({timeout:100});await Promise.resolve();await Promise.resolve();gate.close();await assert.rejects(pending,/关闭/);
});
