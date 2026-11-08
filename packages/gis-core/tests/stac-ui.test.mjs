import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,deferred,act} from './helpers/react-dom.mjs';
import {validateCall} from '../src/gateway.mjs';
const entry=new URL('../src/workbench/StacDialog.tsx',import.meta.url);
const Dialog=await compileComponent(entry,'StacDialog');
const stacBounds=await compileComponent(entry,'stacBounds');
const item={id:'scene-record',item_id:'scene',datetime:'2024-01-10T00:00:00Z',cloud_cover:12,assets:[{key:'red',url:'https://example.org/red.tif',media_type:'image/tiff',roles:['data']},{key:'nir',url:'https://example.org/nir.tif',media_type:'image/tiff',roles:['data']},{key:'thumbnail',url:'https://example.org/thumb.tif',media_type:'image/tiff',roles:['thumbnail']}]};
const receipt={project_id:'p',layer_id:'raster-layer',descriptor:{name:'scene · 像元',width:114,height:227,count:2}};
function fixture(handler){const calls=[];globalThis.fetch=async(_url,options)=>{const call=JSON.parse(options.body);calls.push(call);return {ok:true,json:async()=>({data:await handler(call),status:200})};};return calls;}
test('range requires finite ordered WGS84 coordinates and rejects empty components',()=>{
 assert.deepEqual(stacBounds('114，22.5，114.02，22.52'),[114,22.5,114.02,22.52]);
 for(const input of ['1,,2,3','0,1,0,2','0,86,1,87','a,2,3,4','1,2,3,4,5'])assert.throws(()=>stacBounds(input),/西<东/);
});
test('UI selects real red/NIR assets, retains retry identity and publishes the project-owned receipt',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let fail=true;const imported=[];
 const calls=fixture(call=>{if(call.method==='GET')return {items:[item]};if(fail)throw new Error('连接中断');return receipt;});
 await v.render(React.createElement(Dialog,{projectId:'p',onClose:()=>{},onImported:async value=>imported.push(value)}));
 assert.equal(v.container.querySelector('[aria-label="STAC波段 red"]').checked,true);
 assert.equal(v.container.querySelector('[aria-label="STAC波段 nir"]').checked,true);
 assert.equal(v.container.querySelector('[aria-label="STAC波段 thumbnail"]'),null);
 const form=v.container.querySelectorAll('form')[1];await v.submit(form);assert.match(v.container.textContent,/连接中断/);
 const first=calls.at(-1);assert.equal(first.path,'/v1/projects/p/stac/scene-record/import');assert.deepEqual(first.body.asset_keys,['red','nir']);assert.deepEqual(first.body.bbox,[114,22.5,114.02,22.52]);
 fail=false;await v.submit(form);assert.equal(calls.at(-1).body.request_key,first.body.request_key);assert.deepEqual(imported,[receipt]);assert.match(v.container.textContent,/114 × 227 像元 \/ 2 波段/);
 await v.setInput(v.container.querySelector('[aria-label="STAC范围"]'),'114,22.5,114.01,22.51');await v.submit(form);assert.notEqual(calls.at(-1).body.request_key,first.body.request_key);
});
test('search sends explicit dates and range, and invalid input makes no search request',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=fixture(call=>call.method==='GET'?{items:[]}:{items:[item],truncated:false});
 await v.render(React.createElement(Dialog,{projectId:'p',onClose:()=>{},onImported:async()=>{}}));
 const form=v.container.querySelector('form'),bounds=v.container.querySelector('[aria-label="STAC范围"]');
 await v.setInput(bounds,'1,2,0,3');await v.submit(form);assert.equal(calls.length,1);
 await v.setInput(bounds,'114,22.5,114.02,22.52');await v.submit(form);
 assert.equal(calls.at(-1).path,'/v1/projects/p/stac/search');assert.equal(calls.at(-1).body.datetime,'2024-01-01T00:00:00Z/2024-02-01T23:59:59Z');assert.match(v.container.textContent,/找到 1 景/);
});
test('unmount aborts pending import and does not apply a late response to another project',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const late=deferred(),imported=[];let signal;
 globalThis.fetch=async(_url,options)=>{const call=JSON.parse(options.body);if(call.method==='GET')return {ok:true,json:async()=>({data:{items:[item]}})};signal=options.signal;return late.promise;};
 await v.render(React.createElement(Dialog,{projectId:'old',onClose:()=>{},onImported:async value=>imported.push(value)}));
 await v.submit(v.container.querySelectorAll('form')[1]);await v.render(null);assert.equal(signal.aborted,true);
 await act(async()=>{late.resolve({ok:true,json:async()=>({data:receipt})});await late.promise;});assert.deepEqual(imported,[]);
});
test('gateway exposes project STAC only, with fixed search/import paths',()=>{
 assert.doesNotThrow(()=>validateCall({path:'/v1/projects/p/stac/items'}));
 for(const path of ['/v1/projects/p/stac/search','/v1/projects/p/stac/scene/import'])assert.doesNotThrow(()=>validateCall({method:'POST',path,body:{}}));
 for(const path of ['/v1/resources/stac/search','/v1/projects/p/stac/scene/import?url=secret','/v1/projects/p/stac/arbitrary'])assert.throws(()=>validateCall({method:'POST',path,body:{}}));
});
