import test from 'node:test';
import assert from 'node:assert/strict';
import {wmsTileRoute} from '../src/wms-route.mjs';
import {wmsTileTemplate,wmsAttribution} from '../src/workbench/wmsTiles.mjs';
import {validateCall} from '../src/gateway.mjs';
import {loadLayerContents,layerContentKey} from '../src/workbench/layerResources.mjs';
import {mapLayerKey} from '../src/workbench/stableMapLayers.mjs';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';

test('image route only constructs a fixed project-bound backend request and checks tile coordinates',async()=>{
 const calls=[],route=wmsTileRoute({origin:'http://127.0.0.1:8768'},{fetcher:async(url,options)=>{calls.push({url,options});return new Response(new Uint8Array([137,80,78,71]),{headers:{'content-type':'image/png'}});}});
 const path=wmsTileTemplate('p','l','sha256:abc','demo:blue',7).replace('{z}','2').replace('{x}','2').replace('{y}','1');
 const reply=await route.fetch(new Request('http://dsh.test'+path));assert.equal(reply.status,200);assert.equal(calls[0].url,'http://127.0.0.1:8768/v1/projects/p/layers/l/wms/tile');
 assert.deepEqual(JSON.parse(calls[0].options.body),{version:'sha256:abc',style:'demo:blue',z:2,x:2,y:1});assert.equal(calls[0].options.redirect,'error');
 for(const bad of [path+'&url=https://evil.invalid',path+'&x=1',path.replace('x=2','x=8'),path.replace('project_id=p','project_id=..')])assert.equal((await route.fetch(new Request('http://dsh.test'+bad))).status,400);
 assert.equal(calls.length,1);assert.ok(!wmsAttribution({endpoint:'https://example.org',title:'<script>x</script>'}).includes('<script>'));
});
test('connection revision refreshes only WMS content and style edits preserve source identity',async()=>{
 const layer={id:'l',resource:{kind:'wms',id:'w',version:'v'},style:{wms:{style:''}}},cached={kind:'wms',connection_revision:1};let fetched=0;
 const result=await loadLayerContents({layers:[layer]},[{layer_id:'l',status:'ready',cache_version:2}],{l:cached},{l:layerContentKey(layer)+'|1'},async()=>{fetched++;return {...cached,connection_revision:2};});assert.equal(fetched,1);
 assert.notEqual(mapLayerKey(layer,cached),mapLayerKey(layer,result.contents.l));
 assert.equal(mapLayerKey(layer,cached),mapLayerKey({...layer,style:{wms:{style:'blue'}}},cached));
 assert.doesNotThrow(()=>validateCall({path:'/v1/projects/p/wms/connections'}));
 for(const path of ['/v1/projects/p/wms/connections/c/layers','/v1/projects/p/wms/connections/c/reconnect'])assert.doesNotThrow(()=>validateCall({method:'POST',path,body:{}}));
 assert.throws(()=>validateCall({method:'POST',path:'/v1/projects/p/wms/proxy',body:{url:'secret'}}));
});
test('image route retries one transient tile failure, preserves permanent errors and cancellation',async()=>{
 const path='http://dsh.test'+wmsTileTemplate('p','l','v').replace('{z}','0').replace('{x}','0').replace('{y}','0');
 for(const statuses of [[502,200],[502,502],[409]]){
  let count=0;const route=wmsTileRoute({origin:'http://127.0.0.1:8768'},{fetcher:async()=>{const status=statuses[count++];return status===200?new Response(new Uint8Array([137,80]),{headers:{'content-type':'image/png'}}):Response.json({detail:'source unavailable'},{status});}});
  assert.equal((await route.fetch(new Request(path))).status,statuses.at(-1));assert.equal(count,statuses.length);
 }
 const abort=new AbortController();let count=0;const route=wmsTileRoute({origin:'http://127.0.0.1:8768'},{fetcher:async()=>{count++;abort.abort();return Response.json({detail:'cancelled'},{status:502});}});
 await route.fetch(new Request(path,{signal:abort.signal}));assert.equal(count,1);
});
test('WMS window keeps retry keys and disconnect/reconnect refreshes project content',async t=>{
 const Dialog=await compileComponent(new URL('../src/workbench/WmsDialog.tsx',import.meta.url),'WmsDialog'),v=await domHarness();t.after(()=>v.cleanup());
 const connection={id:'c',name:'GeoServer',active:true,endpoint:'https://ahocevar.com/geoserver/wms',layers:[{name:'workspace:roads',title:'Roads',crs:['EPSG:3857'],styles:['blue']}]};let fail=true;const calls=[],imported=[],changed=[];
 globalThis.fetch=async(_url,options)=>{const call=JSON.parse(options.body);calls.push(call);let value;if(call.method==='GET')value={connections:[connection]};else if(call.path.endsWith('/layers')){if(fail)throw new Error('try again');value={project_id:'p',layer_id:'l',descriptor:{name:'Roads'}};}else value={...connection,active:!call.path.endsWith('/disconnect')};return {ok:true,json:async()=>({status:200,data:value})};};
 await v.render(React.createElement(Dialog,{projectId:'p',onClose(){},onImported:async value=>imported.push(value),onConnectionChanged:async()=>changed.push(true)}));
 const form=v.container.querySelectorAll('form')[1];await v.submit(form);const key=calls.at(-1).body.request_key;fail=false;await v.submit(form);assert.equal(calls.at(-1).body.request_key,key);assert.equal(imported[0].project_id,'p');
 await v.click([...v.container.querySelectorAll('button')].find(button=>button.textContent==='断开连接'));assert.equal(changed.length,1);assert.match(v.container.textContent,/已断开连接/);
 await v.click([...v.container.querySelectorAll('button')].find(button=>button.textContent==='重新连接'));assert.equal(changed.length,2);assert.match(v.container.textContent,/连接已恢复/);
});
