import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {LlmAdapter} from '@deepseek-ai/dsh-llm';
import {createAgentRuntime,visibleEvents} from '../src/agent-runtime.mjs';

function fixture(){
 const projects=new Map(['one','two'].map(id=>[id,{id,name:id,revision:1,layers:[]}])) ;
 return {async data({path}){const id=path.split('/')[3];if(path.endsWith('/context')&&projects.has(id))return projects.get(id);throw new Error('unknown project');}};
}
class Echo extends LlmAdapter {
 requests=[];
 async *stream(options){this.requests.push(options);yield {type:'text-delta',index:0,text:'已核验'};yield {type:'finish',reason:{kind:'stop'}};}
}

test('public DSH runtime injects scoped project and skill, streams, isolates and resumes persisted sessions',async()=>{
 const home=await mkdtemp(join(tmpdir(),'geospace-agent-')),routes=new Map(),api=fixture();
 let runtime=await createAgentRuntime({home,routes,api,modelConfig:{provider:'test',model:'echo'}});
 try {
  const adapter=new Echo();runtime.root.llm.registerAdapter(['test'],adapter);
  const rec=await runtime.open('one'),other=await runtime.open('two');
  const seen=[];const off=runtime.subscribe(rec,()=>seen.push(runtime.snapshot(rec)));
  const prompt=await runtime.root.systemPrompt.assemble({scope:rec.agent,agent:rec.agent});
  assert.ok(prompt.contexts.some(c=>c.name==='geospace:analysis-skill'&&c.text.includes('六步执行流程')));
  assert.ok(prompt.contexts.some(c=>c.name==='geospace:project'&&JSON.parse(c.text).id==='one'));
  await runtime.send(rec,'请核验');await rec.agent.whenIdle();off();
  assert.ok(seen.some(s=>s.partial==='已核验'),'text deltas reach subscribers');
  assert.deepEqual(runtime.snapshot(rec).messages.map(m=>m.role),['user','assistant']);
  assert.equal(runtime.snapshot(other).messages.length,0);
  assert.equal(adapter.requests.length,1);
  assert.ok(adapter.requests[0].messages.some(m=>m.source?.kind==='runtime-context'));
  await runtime.close();runtime=await createAgentRuntime({home,routes:new Map(),api,modelConfig:{provider:'test',model:'echo'}});
  const restored=await runtime.open('one');assert.equal(runtime.snapshot(restored).messages[1].text,'已核验');
 } finally {await runtime.close();await rm(home,{recursive:true,force:true});}
});

test('cancel interrupts the DSH stream and never reports completion',async()=>{
 const home=await mkdtemp(join(tmpdir(),'geospace-stop-'));
 const runtime=await createAgentRuntime({home,routes:new Map(),api:fixture(),modelConfig:{provider:'test',model:'slow'}});
 try {
  let started;const ready=new Promise(resolve=>started=resolve);
  class Slow extends LlmAdapter{async *stream({signal}){yield {type:'text-delta',index:0,text:'处理中'};started();await new Promise(resolve=>{if(signal.aborted)resolve();else signal.addEventListener('abort',resolve,{once:true});});yield {type:'finish',reason:{kind:'aborted',failure:{code:'ABORTED',message:'stopped'}}};}}
  runtime.root.llm.registerAdapter(['test'],new Slow());const rec=await runtime.open('one');await runtime.send(rec,'慢任务');await ready;await runtime.cancel(rec);
  assert.equal(rec.agent.status,'idle');assert.ok(runtime.snapshot(rec).messages.some(m=>m.role==='notice'&&m.text.includes('已停止')));
 } finally {await runtime.close();await rm(home,{recursive:true,force:true});}
});

test('message projection hides runtime metadata and correlates actual toolCallId',()=>{
 const rows=visibleEvents([
  {seq:1,type:'user/message',data:{source:{kind:'runtime-context'},content:[{type:'text',text:'private context'}]}},
  {seq:2,type:'tool/call',data:{callId:'call-1',name:'gis_run'}},
  {seq:3,type:'tool/result',data:{message:{toolCallId:'call-1',isError:true,content:[{type:'text',text:'bad CRS'}]}}}
 ]);
 assert.equal(rows.length,1);assert.equal(rows[0].status,'failed');assert.equal(rows[0].result,'bad CRS');
});

test('references revalidate on send and stale or foreign selections never submit a message',async()=>{
 const home=await mkdtemp(join(tmpdir(),'geospace-ref-')),api=fixture();
 api.reply=async({body})=>body.version==='stale'?{status:409}:{status:200,data:{...body,project_id:'one',name:'学校'}};
 const runtime=await createAgentRuntime({home,routes:new Map(),api,modelConfig:{provider:'test',model:'echo'}});
 try {
  runtime.root.llm.registerAdapter(['test'],new Echo());const rec=await runtime.open('one');
  const ref={project_id:'one',type:'layer',id:'schools',version:'ver1'};
  await assert.rejects(runtime.send(rec,'查询',[{...ref,project_id:'two'}]),/不属于/);
  await assert.rejects(runtime.send(rec,'查询',[{...ref,version:'stale'}]),/变化/);
  assert.equal(runtime.snapshot(rec).messages.length,0);
  await runtime.send(rec,'查询',[ref]);await rec.agent.whenIdle();
  assert.match(runtime.snapshot(rec).messages[0].text,/引用图层：学校（R1）/);
 } finally {await runtime.close();await rm(home,{recursive:true,force:true});}
});
