import test from 'node:test';
import assert from 'node:assert/strict';
import {solarLight,tilePool} from '../src/workbench/globeTerrain.mjs';

test('shared tiles survive one reader abort, transfer and LRU eviction', async()=>{
 let reads=0;
 const pool=tilePool(async({url},abort)=>{
   reads++;
   await Promise.resolve();
   if(abort.signal.aborted)throw Error('aborted');
   return {data:Uint8Array.of(Number(url)).buffer};
 },1);
 const a=new AbortController();
 const first=pool({url:'1'},a), second=pool({url:'1'},new AbortController());
 a.abort();
 const bytes=(await first).data;
 structuredClone(bytes,{transfer:[bytes]});
 assert.equal(new Uint8Array((await second).data)[0],1);
 assert.equal(reads,1);
 await pool({url:'2'},new AbortController());
 await pool({url:'1'},new AbortController());
 assert.equal(reads,3);
 const last=new AbortController(), canceled=pool({url:'3'},last);
 last.abort();
 await assert.rejects(canceled,/aborted/);
});
test('solar lighting has east morning, west afternoon, and no night contribution',()=>{
 assert.ok(solarLight(30,172,9).azimuth<180);
 assert.ok(solarLight(30,172,15).azimuth>180);
 assert.equal(solarLight(30,172,0).strength,0);
});
