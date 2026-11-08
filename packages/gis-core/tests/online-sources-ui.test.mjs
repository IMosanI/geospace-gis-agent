import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,deferred,act} from './helpers/react-dom.mjs';
const Dialog=await compileComponent(new URL('../src/workbench/OnlineSourcesDialog.tsx',import.meta.url),'OnlineSourcesDialog');
const source={id:'s',name:'服务',kind:'ogc_features',endpoint:'https://demo.pygeoapi.io/stable',collections:[{id:'obs',title:'观测点'}],collections_truncated:false};
function fixture(handler){
 const calls=[];
 globalThis.fetch=async(_url,options)=>{const call=JSON.parse(options.body);calls.push(call);const value=await handler(call);return {ok:true,json:async()=>({status:200,data:value})};};
 return calls;
}
const initial=call=>call.path==='/v1/source-adapters'?{adapters:[{kind:'ogc_features',name:'OGC'}]}:call.method==='GET'?{sources:[source]}:undefined;
test('online import validates range, binds original project and preserves retry key after failure',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let fail=true;const imported=[];
 const calls=fixture(call=>{
  const value=initial(call);if(value)return value;
  if(fail)throw new Error('network failed');
  return {project_id:'p',layer_id:'l',descriptor:{name:'服务 · 快照',feature_count:2}};
 });
 await v.render(React.createElement(Dialog,{projectId:'p',onClose:()=>{},onImported:async receipt=>imported.push(receipt)}));
 assert.equal(v.modalCalls.length,1);const forms=v.container.querySelectorAll('form');
 await v.setInput(v.container.querySelector('[aria-label="在线查询范围"]'),'1,2,0,3');await v.submit(forms[1]);assert.match(v.container.textContent,/西<东/);assert.equal(calls.length,2);
 await v.setInput(v.container.querySelector('[aria-label="在线查询范围"]'),'100,20,110,40');await v.submit(forms[1]);assert.match(v.container.textContent,/network failed/);
 const first=calls.at(-1);assert.equal(first.path,'/v1/projects/p/sources/s/import');assert.deepEqual(first.body.bbox,[100,20,110,40]);
 fail=false;await v.submit(forms[1]);assert.equal(calls.at(-1).body.request_key,first.body.request_key);assert.equal(imported[0].project_id,'p');assert.match(v.container.textContent,/2 个要素/);
 await v.setInput(v.container.querySelector('[aria-label="在线图层名称"]'),'新图层');await v.submit(forms[1]);assert.notEqual(calls.at(-1).body.request_key,first.body.request_key);
});
test('online connection discovery rejects credential/query URLs before request and adds collections',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=fixture(call=>initial(call)||{...source,id:'new',name:'新服务'});
 await v.render(React.createElement(Dialog,{projectId:'p',onClose:()=>{},onImported:async()=>{}}));
 const input=v.container.querySelector('[aria-label="在线服务地址"]'),form=v.container.querySelector('form');
 await v.setInput(input,'https://demo.pygeoapi.io/stable?token=private');await v.submit(form);assert.equal(calls.length,2);assert.match(v.container.textContent,/查询参数/);
 await v.setInput(input,'https://demo.pygeoapi.io/stable');await v.submit(form);assert.equal(calls.at(-1).path,'/v1/projects/p/sources');assert.equal(v.container.querySelector('[aria-label="已保存连接"]').value,'new');
});
test('closing a dialog cancels discovery and ignores late imports without publishing to another view',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const late=deferred(),receipts=[];let child;
 globalThis.fetch=async(_url,options)=>{const call=JSON.parse(options.body),value=initial(call);if(value)return {ok:true,json:async()=>({data:value})};child=options.signal;return late.promise;};
 await v.render(React.createElement(Dialog,{projectId:'old',onClose:()=>{},onImported:async value=>receipts.push(value)}));
 let pending;await act(async()=>{const form=v.container.querySelectorAll('form')[1];form.dispatchEvent(new v.window.Event('submit',{bubbles:true,cancelable:true}));});
 await v.render(null);assert.equal(child.aborted,true);
 await act(async()=>{late.resolve({ok:true,json:async()=>({data:{project_id:'old',descriptor:{name:'late',feature_count:1}}})});await late.promise;});
 assert.deepEqual(receipts,[]);
});
