import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {webcrypto} from 'node:crypto';
import {createWasmLoader} from '../src/processing/asset.mjs';
import {wasmAssetRoute} from '../src/wasm-asset-route.mjs';
import {wasmContract} from '../src/processing/contract.mjs';
const bytes=await readFile(new URL('../node_modules/geolibre-wasm/geolibre-cli.wasm',import.meta.url));
test('Host serves only the pinned, validated packaged WASM through a fixed route',async()=>{
  let reads=0;const route=wasmAssetRoute({read:async()=>{reads++;return bytes;}});
  assert.equal(route.path,wasmContract.asset.route);assert.deepEqual(route.methods,['GET']);
  for(let i=0;i<2;i++){
    const response=await route.fetch(new Request('http://localhost'+route.path));
    assert.equal(response.status,200);assert.equal(response.headers.get('content-type'),'application/wasm');
    assert.equal((await response.arrayBuffer()).byteLength,wasmContract.asset.bytes);
  }
  assert.equal(reads,1);
  assert.equal((await route.fetch(new Request('http://localhost'+route.path+'?path=../../secret'))).status,400);
  const bad=wasmAssetRoute({read:async()=>new Uint8Array(1)});
  assert.equal((await bad.fetch(new Request('http://localhost'+bad.path))).status,503);
});
test('client lazily verifies full SHA256 and caches successful bytes only',async()=>{
  let fetches=0;
  const load=createWasmLoader({cryptoApi:webcrypto,fetcher:async(url)=>{fetches++;assert.equal(url,wasmContract.asset.route);return new Response(bytes,{headers:{'content-length':String(bytes.length)}});}});
  const first=await load();assert.equal(first.byteLength,bytes.length);assert.equal(await load(),first);assert.equal(fetches,1);
  const abort=new AbortController();abort.abort();await assert.rejects(load(abort.signal),{name:'AbortError'});
});
test('failed, truncated and tampered responses are retryable and never cached',async()=>{
  let calls=0;
  const broken=Uint8Array.from(bytes);broken[100]^=1;
  const load=createWasmLoader({cryptoApi:webcrypto,fetcher:async()=>{calls++;return new Response(calls===1?broken:bytes);}});
  await assert.rejects(load(),/校验失败/);assert.equal((await load()).length,bytes.length);assert.equal(calls,2);
  const truncated=createWasmLoader({cryptoApi:webcrypto,fetcher:async()=>new Response(new Uint8Array(3))});await assert.rejects(truncated(),/不完整/);
  const overflow=createWasmLoader({cryptoApi:webcrypto,fetcher:async()=>new Response(new Uint8Array(bytes.length+1))});await assert.rejects(overflow(),/大小限制/);
});
