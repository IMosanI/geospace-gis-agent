import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';
const mockMap={name:'map',setup(build){build.onResolve({filter:/[.]\/MapPane/},()=>({path:'map',namespace:'mock'}));build.onLoad({filter:/.*/,namespace:'mock'},()=>({contents:'export const MapPane=()=>null;',loader:'js'}));}};
const Workbench=await compileComponent(new URL('../src/workbench/Workbench.tsx',import.meta.url),'Workbench',[mockMap]);

test('unavailable service keeps project writes disabled and exposes diagnostics; retry loads ready catalog',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const old=globalThis.ResizeObserver;globalThis.ResizeObserver=class{observe(){}disconnect(){}};t.after(()=>{if(old)globalThis.ResizeObserver=old;else delete globalThis.ResizeObserver;});
 let ready=false;const calls=[];
 globalThis.fetch=async(url,options)=>{
  calls.push(url);
  if(url==='/api/geospace/runtime/start')return new Response('{}');
  if(url==='/api/geospace/status')return {ok:true,status:200,json:async()=>({state:ready?'ready':'unavailable',message:ready?'GIS服务已连接。':'GIS服务未监听该端口。',backend_origin:'http://127.0.0.1:18768',plugin_version:'test',...(ready?{service:{service_version:'0.5.0',protocol_version:1,runtime:{os:'Linux',mode:'wsl',python:'3.12'},catalog:{tool_count:29,enabled_module_count:9},checks:{}}}:{})})};
  const call=JSON.parse(options.body);calls.push(call.path);return {ok:true,json:async()=>({status:200,data:call.path==='/v1/projects'?{projects:[]}:{tools:[]}})};
 };
 await v.render(React.createElement(Workbench,{renderAssistant:()=>null}));
 assert.ok(v.container.textContent.includes('GIS服务未监听该端口'));assert.ok(!calls.includes('/v1/projects'));
 const create=[...v.container.querySelectorAll('button')].find(b=>b.textContent==='新建工程');assert.equal(create.disabled,true);
 await v.click([...v.container.querySelectorAll('button')].find(b=>b.textContent==='GIS 服务检查'));
 assert.equal(v.container.querySelector('[aria-label="GIS服务地址"]').value,'http://127.0.0.1:18768');
 ready=true;await v.click([...v.container.querySelectorAll('button')].find(b=>b.textContent==='重新检查并连接'));
 assert.ok(calls.includes('/v1/projects'));assert.ok(v.container.textContent.includes('0.5.0'));assert.equal(create.disabled,false);
});
