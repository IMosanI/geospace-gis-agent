import test from 'node:test';import assert from 'node:assert/strict';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
import {executeVector} from '../src/processing/vector.mjs';
const Queue=await compileComponent(new URL('../src/workbench/BrowserTaskQueue.tsx',import.meta.url),'BrowserTaskQueue');
async function environment(t,{model=false,authorized=false,paused=false}={}){
 const v=await domHarness(),saved={Worker:globalThis.Worker,create:URL.createObjectURL,revoke:URL.revokeObjectURL},calls=[],workers=[],changed=[];
 const source={kind:'dataset',id:'d',version:'v'},task={id:'task',status:'queued',model_run_id:model?'run':null,request:{tool_id:'vector.query',input:{source:{kind:'dataset',id:'d'}},output_name:'学校查询'},execution:{location:'browser',sources:{source:{layer_id:'layer',resource:source}}}};
 const job={engine_id:'browser-jsts',engine_version:'1.0.0',computation:{tool_id:'vector.query',tool_version:'2.1.0',input:task.request.input,collections:{source:{type:'FeatureCollection',features:[{type:'Feature',geometry:{type:'Point',coordinates:[114,22]},properties:{name:'学校'}}]}}}};
 globalThis.fetch=async(_u,o)=>{const c=JSON.parse(o.body);calls.push(c);let data={};if(c.path.endsWith('/claim'))data={lease_token:'token'};else if(c.path.endsWith('/input'))data=job;else if(c.path.endsWith('/result'))data={id:'task',status:'succeeded'};return {ok:true,json:async()=>({data})};};
 class Worker{constructor(){workers.push(this);}postMessage(p){this.payload=p;if(!paused)this.onmessage({data:{result:executeVector(p)}});}terminate(){this.terminated=true;}}
 globalThis.Worker=Worker;URL.createObjectURL=()=> 'blob:test';URL.revokeObjectURL=()=>{};
 t.after(async()=>{await v.cleanup();globalThis.Worker=saved.Worker;URL.createObjectURL=saved.create;URL.revokeObjectURL=saved.revoke;});
 const props={project:{id:'p',layers:[{id:'layer',name:'学校',resource:source}]},tasks:[task],authorizedRuns:new Set(authorized?['run']:[]),onChanged:()=>changed.push(true)};
 await v.render(React.createElement(Queue,props));return {v,props,calls,workers,changed,button:name=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===name)};
}
test('assistant task waits for explicit workbench action, then uses browser worker and same task route',async t=>{
 const e=await environment(t);assert.equal(e.calls.length,0);assert.match(e.v.container.textContent,/学校查询/);await e.v.click(e.button('在浏览器执行'));assert.equal(e.workers.length,1);assert.ok(e.workers[0].terminated);assert.equal(e.calls.at(-1).path,'/v1/projects/p/tasks/task/browser/result');assert.equal(e.changed.length,1);
});
test('model Run authorizes its browser nodes; unrelated models remain waiting',async t=>{
 const e=await environment(t,{model:true,authorized:true});assert.equal(e.workers.length,1);assert.equal(e.changed.length,1);
 const next={...e.props.tasks[0],id:'other',model_run_id:'other-run'};await e.v.render(React.createElement(Queue,{...e.props,tasks:[next]}));assert.equal(e.workers.length,1);await e.v.click(e.button('执行此模型的浏览器步骤'));assert.equal(e.workers.length,2);
});
test('closing a running workbench terminates worker and requeues its existing task without publication',async t=>{
 const e=await environment(t,{paused:true});await e.v.click(e.button('在浏览器执行'));const w=e.workers[0];assert.equal(e.button('改用 GIS 服务').disabled,true);assert.match(e.v.container.querySelector('article').textContent,/浏览器计算中/);await e.v.render(null);assert.ok(w.terminated);assert.equal(e.calls.filter(c=>c.path.endsWith('/result')).length,0);assert.equal(e.calls.at(-1).path,'/v1/projects/p/tasks/task/browser/release');assert.equal(e.calls.at(-1).body.outcome,'queued');
});
