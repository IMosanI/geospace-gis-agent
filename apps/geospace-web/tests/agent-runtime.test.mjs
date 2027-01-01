import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {LlmAdapter, ToolCallId} from '@deepseek-ai/dsh-llm';
import {allowInPlan} from '../src/agent-policy.mjs';
import {createAgentRuntime,visibleEvents} from '../src/agent-runtime.mjs';

test('planning can inspect project contents but cannot change files, layers or task state',()=>{
 for (const [tool,actions] of Object.entries({gis_library:['list','preview','history','join_preview'],gis_layer:['list'],gis_task:['list','wait','status']})) {
  for (const action of actions) assert.equal(allowInPlan(tool,{action}),true);
 }
 for (const [tool,actions] of Object.entries({gis_library:['write','import','xy','join','save_result','trash','restore','restore_layer','rollback'],gis_layer:['show','hide','style','remove','undo','redo','rename','locate'],gis_task:['cancel']})) {
  for (const action of actions) assert.equal(allowInPlan(tool,{action}),false);
 }
});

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

test('standalone profile enables summary context, {layer} resolution, gis_pipeline, and gis_preview without touching DSH contracts', async () => {
 const home = await mkdtemp(join(tmpdir(), 'geospace-standalone-prof-'));
 const calls = [];
 const TINY_PNG_B64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
 const api = {
  async data({ method = 'GET', path, body }) {
   calls.push({ method, path, body });
   if (path.startsWith('/v1/projects/one/context')) {
    return {
     id: 'one',
     name: 'Standalone Proj',
     revision: 1,
     layers: [{ id: 'lyr-1', name: 'Water', kind: 'raster', resource: { kind: 'raster', id: 'ras-1', version: 'v1' } }],
    };
   }
   if (path === '/v1/projects/one' && method === 'GET') return {revision:7,layers:[{id:'lyr-1',name:'Water'}]};
   if (path === '/v1/projects/one/library' && method === 'POST') return {path:body.path,version:body.version+1};
   if (path === '/v1/projects/one/map-command' && method === 'POST') return body;
   if (path === '/v1/projects/one/tasks/task-1/cancel' && method === 'POST') return {status:'cancelled'};
   if (path === '/v1/projects/one/tasks/preflight') return { valid: true, cache_hit: false, issues: [] };
   if (path === '/v1/projects/one/tasks' && method === 'POST') return { id: 'task-1', status: 'queued', request: body };
   if (path === '/v1/projects/one/pipelines' && method === 'GET') return {pipelines:[]};
   if (path === '/v1/projects/one/pipelines/pipe-a?wait_seconds=0' && method === 'GET') return {status:'running'};
   if (path === '/v1/projects/one/pipelines/pipe-a/cancel' && method === 'POST') return {status:'cancelled'};
   if (path === '/v1/projects/one/pipelines' && method === 'POST') return { status: 'succeeded', steps: [] };
   if (path === '/v1/projects/one/layers/lyr-1/content') return { kind: 'raster', descriptor: { id: 'ras-1' }, preview_url: '/v1/rasters/ras-1/preview.png', bounds: [115, 28, 116, 29] };
   if (path === '/v1/formats' && method === 'GET') return { export: { vector: { gpkg: {} }, raster: { cog: {} } } };
   throw new Error('Unhandled ' + method + ' ' + path);
  },
  async reply({ method = 'GET', path }) {
   calls.push({ method, path });
   if (path.startsWith('/v1/projects/one/tasks/task-1/wait')) return { status: 200, data: { id: 'task-1', status: 'succeeded', artifact_id: 'art-1', output_layer_id: null, output_resource:{kind:'artifact',id:'art-1',version:'sha256:test'} } };
   if (path === '/v1/rasters/ras-1/preview.png') return { status: 200, encoding: 'base64', media_type: 'image/png', data: TINY_PNG_B64 };
   if (path === '/v1/projects/one/layers/lyr-1/export' && method === 'POST') return { status: 200, encoding: 'base64', media_type: 'image/tiff', data: Buffer.from('mock-cog').toString('base64') };
   return { status: 404, data: {} };
  },
 };
 const runtime = await createAgentRuntime({ home, routes: new Map(), api, modelConfig: { provider: 'test', model: 'echo' } });
 try {
  const registered = runtime.root.tools;
  // Assert tools exist cleanly through root registry / invoke via execute
  const rec = await runtime.open('one');
  assert.ok(calls.some(c => c.path === '/v1/projects/one/context?detail=summary'));
  await runtime.root.systemPrompt.assemble({ scope: rec.agent, agent: rec.agent });
  assert.ok(calls.filter(c => c.path === '/v1/projects/one/context?detail=summary').length >= 2);

  const signal = new AbortController().signal;
  const runTool = registered.get('gis_run');
  const pipeTool = registered.get('gis_pipeline');
  const prevTool = registered.get('gis_preview');
  assert.ok(runTool && pipeTool && prevTool);

  const invoke=(name,args)=>registered.get(name).execute({project_id:'one',...args},{signal,agent:rec.agent});
  assert.deepEqual(await invoke('gis_library',{action:'write',path:'成果/记录.md',text:'摘要',version:0}),{path:'成果/记录.md',version:1});
  await assert.rejects(async()=>invoke('gis_library',{action:'write',path:'notes.md',content_base64:'eA=='}));
  assert.deepEqual(await invoke('gis_layer',{action:'rename',layer_id:'lyr-1',name:'水域'}),
        {action:'layer',revision:7,origin:'agent',layer_id:'lyr-1',name:'水域'});
  await assert.rejects(async()=>invoke('gis_layer',{action:'typo',layer_id:'lyr-1'}));
  assert.equal((await invoke('gis_layer',{action:'undo'})).action,'undo');
  assert.equal((await invoke('gis_task',{task_id:'task-1',action:'cancel'})).status,'cancelled');

  const runOut = await runTool.execute({ project_id: 'one', tool_id: 'raster.otsu', input: { source: { layer: 'Water' } }, publish_layer: false }, { signal, agent: rec.agent });
  assert.equal(runOut.status, 'succeeded');
  assert.deepEqual(runOut.output_resource,{kind:'artifact',id:'art-1',version:'sha256:test'});
  const postTask = calls.find(c => c.method === 'POST' && c.path === '/v1/projects/one/tasks');
  assert.deepEqual(postTask.body.input.source, { kind: 'raster', id: 'ras-1', version:'v1' });
  assert.equal(postTask.body.publish_layer, false);

  const dryOut = await runTool.execute({ project_id: 'one', tool_id: 'raster.otsu', input: {}, dry_run: true }, { signal, agent: rec.agent });
  assert.equal(dryOut.valid, true);

  const pipeOut = await pipeTool.execute({ project_id: 'one', steps: [{ id: 's1', tool_id: 'raster.otsu', input: { source: { layer: 'Water' } } }] }, { signal, agent: rec.agent });
  assert.equal(pipeOut.status, 'succeeded');
  const receipt = {project_id:'one', pipeline_id:'pipe-a'};
  assert.deepEqual((await pipeTool.execute({project_id:'one', action:'list'}, {signal,agent:rec.agent})).pipelines, []);
  assert.equal((await pipeTool.execute({...receipt, action:'status'}, {signal,agent:rec.agent})).status, 'running');
  assert.equal((await pipeTool.execute({...receipt, action:'cancel'}, {signal,agent:rec.agent})).status, 'cancelled');

  const prevOut = await prevTool.execute({ project_id: 'one', layer: 'Water' }, { signal, agent: rec.agent });
  assert.equal(prevOut.layer_id, 'lyr-1');
  assert.ok(prevOut.file_path.endsWith('preview-lyr-1.png'));

  const expTool = registered.get('gis_export');
  assert.ok(expTool);
  const fmtsOut = await expTool.execute({ project_id: 'one', action: 'formats' }, { signal, agent: rec.agent });
  assert.ok(fmtsOut.export.raster.cog);
  const cogOut = await expTool.execute({ project_id: 'one', layer: 'Water', format: 'cog', target_crs: 'EPSG:3857' }, { signal, agent: rec.agent });
  assert.equal(cogOut.exported, true);
  assert.ok(cogOut.file_path.endsWith('.tif'));
 } finally {
  await runtime.close();
  await rm(home, { recursive: true, force: true });
 }
});

test('gis_ask_user pauses turn with structured pending_question, resumes on user answer, and cleans up on cancel/stop', async () => {
 const home = await mkdtemp(join(tmpdir(), 'geospace-ask-'));
 const runtime = await createAgentRuntime({ home, routes: new Map(), api: fixture(), modelConfig: { provider: 'test', model: 'asker' } });
 try {
  let step = 0;
  class AskingLlm extends LlmAdapter {
   requests = [];
   async *stream(options) {
    this.requests.push(options);
    step++;
    if (step === 1) {
     const args = JSON.stringify({ project_id: 'one', title: '确认缓冲参数', reason: '缺少缓冲区距离与单位', questions: [{ id: 'dist', label: '缓冲距离', type: 'number', unit: 'm', default: 100 }, { id: 'dissolve', label: '是否融合重叠区域', type: 'boolean', default: true }] });
     yield { type: 'block-start', index: 0, blockType: 'tool-call' };
     yield { type: 'tool-call-delta', index: 0, id: ToolCallId('call-ask-1'), name: 'gis_ask_user', argumentsDelta: args };
     yield { type: 'block-end', index: 0, block: { type: 'tool-call', id: ToolCallId('call-ask-1'), name: 'gis_ask_user', arguments: args } };
     yield { type: 'finish', reason: { kind: 'tool-calls' } };
    } else if (step === 2) {
     const last = options.messages.at(-1);
     const contentText = JSON.stringify(last);
     assert.match(contentText, /250/);
     yield { type: 'text-delta', index: 0, text: '已按 250 m 确认参数完成准备。' };
     yield { type: 'finish', reason: { kind: 'stop' } };
    } else if (step === 3) {
     const args = JSON.stringify({ project_id: 'one', questions: [{ id: 'crs', label: '目标坐标系', type: 'select', options: ['EPSG:4490', 'EPSG:32650'] }] });
     yield { type: 'block-start', index: 0, blockType: 'tool-call' };
     yield { type: 'tool-call-delta', index: 0, id: ToolCallId('call-ask-2'), name: 'gis_ask_user', argumentsDelta: args };
     yield { type: 'block-end', index: 0, block: { type: 'tool-call', id: ToolCallId('call-ask-2'), name: 'gis_ask_user', arguments: args } };
     yield { type: 'finish', reason: { kind: 'tool-calls' } };
    } else {
     yield { type: 'text-delta', index: 0, text: '用户已取消参数确认。' };
     yield { type: 'finish', reason: { kind: 'stop' } };
    }
   }
  }
  runtime.root.llm.registerAdapter(['test'], new AskingLlm());
  const rec = await runtime.open('one');

  // 1. Trigger turn that invokes gis_ask_user
  await runtime.send(rec, '帮我做个缓冲区分析');
  await new Promise(resolve => {
   const off = runtime.subscribe(rec, () => {
    if (runtime.snapshot(rec).pending_question) { off(); resolve(); }
   });
   if (runtime.snapshot(rec).pending_question) { off(); resolve(); }
  });
  const q1 = runtime.snapshot(rec).pending_question;
  assert.equal(q1.title, '确认缓冲参数');
  assert.equal(q1.questions[0].type, 'number');

  // 2. Submit user answers -> resumes tool execution -> finishes turn & clears pending_question
  await assert.rejects(runtime.answer(rec, { question_id: 'wrong-id', answers: {} }), /没有待确认/);
  await runtime.answer(rec, { question_id: q1.id, answers: { dist: '250', dissolve: true }, note: '保持原坐标系' });
  await rec.agent.whenIdle();
  assert.equal(runtime.snapshot(rec).pending_question, null);
  assert.match(runtime.snapshot(rec).messages.at(-1).text, /250 m/);

  // 3. Cancelled response also resolves cleanly and clears pending_question
  await runtime.send(rec, '再重投影一次');
  await new Promise(resolve => {
   const off = runtime.subscribe(rec, () => {
    if (runtime.snapshot(rec).pending_question) { off(); resolve(); }
   });
   if (runtime.snapshot(rec).pending_question) { off(); resolve(); }
  });
  const q2 = runtime.snapshot(rec).pending_question;
  await runtime.answer(rec, { question_id: q2.id, cancelled: true });
  await rec.agent.whenIdle();
  assert.equal(runtime.snapshot(rec).pending_question, null);
  assert.match(runtime.snapshot(rec).messages.at(-1).text, /已取消/);
 } finally {
  await runtime.close();
  await rm(home, { recursive: true, force: true });
 }
});

test('agent threads isolate messages, questions and project permissions, preserve the default session',async()=>{
 const home=await mkdtemp(join(tmpdir(),'geospace-threads-'));
 const runtime=await createAgentRuntime({home,routes:new Map(),api:fixture(),modelConfig:{provider:'test',model:'echo'}});
 try {
  runtime.root.llm.registerAdapter(['test'],new Echo());
  const main=await runtime.open('one'), alt=await runtime.open('one','a'.repeat(32));
  assert.equal(main.agent.id,'gis-one');
  await assert.rejects(runtime.open('one','bad/thread'));
  await runtime.send(alt,'计划',[],true);await alt.agent.whenIdle();
  assert.equal(runtime.snapshot(main).messages.length,0);
  assert.equal(runtime.snapshot(alt).messages.length,2);
  const exec={signal:new AbortController().signal,agent:alt.agent};
  const tools=runtime.root.tools;
  await assert.rejects(async()=>tools.get('gis_context').execute({project_id:'two'},exec),/对应工程/);
  await assert.rejects(async()=>tools.get('gis_run').execute({project_id:'one',tool_id:'test',input:{}},exec),/计划模式/);
  const pending=tools.get('gis_ask_user').execute({project_id:'one',questions:[{id:'height',type:'number',label:'高程'}]},exec);
  await new Promise(done=>setTimeout(done,20));
  const q=runtime.snapshot(alt).pending_question;
  assert.ok(!runtime.snapshot(main).pending_question);
  assert.equal(q.project_id,'one');
  await runtime.answer(alt,{question_id:q.id,answers:{height:100}});
  assert.equal((await pending).answers.height,100);
 }finally{await runtime.close();await rm(home,{recursive:true,force:true})}
});

test('map batches require matching preview and explicit consent in the same conversation',async()=>{
 const home=await mkdtemp(join(tmpdir(),'geospace-plans-'));
 const api=fixture(),read=api.data;
 let applied=0;
 api.data=async req=>{
  if(!req.path.endsWith('/map-plan'))return read(req);
  if(req.body.mode==='apply')applied++;
  return req.body;
 };
 const runtime=await createAgentRuntime({home,routes:new Map(),api,modelConfig:{provider:'test',model:'echo'}});
 try {
  const rec=await runtime.open('one');
  const args={project_id:'one',revision:1,steps:[{action:'camera',view:{zoom:9}}]};
  const call=(mode)=>runtime.root.tools.get('gis_map_plan').execute({...args,mode},{agent:rec.agent,signal:new AbortController().signal});
  await assert.rejects(call('apply'),/先预览/);
  await call('preview');
  for(const apply of [false,true]){
   const pending=call('apply');
   await new Promise(resolve=>setImmediate(resolve));
   const q=runtime.snapshot(rec).pending_question;
   assert.equal(applied,0);
   await assert.rejects(runtime.answer(rec,{question_id:q.id,answers:{apply:'false'}}),/是或否/);
   await runtime.answer(rec,{question_id:q.id,answers:{apply}});
   await pending;
  }
  assert.equal(applied,1);
  await assert.rejects(call('apply'),/先预览/);
 }finally{await runtime.close();await rm(home,{recursive:true,force:true})}
});
