import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
import {pythonExamples} from '../src/workbench/pythonExamples.mjs';
const Dialog=await compileComponent(new URL('../src/workbench/PythonGisDialog.tsx',import.meta.url),'PythonGisDialog');
const source={kind:'dataset',id:'source',version:'v1'};
const project={id:'project',layers:[{id:'layer',name:'学校',resource:source},{id:'missing',name:'缺源层',resource:{...source,id:'missing'}}]};
const contents={layer:{kind:'vector',descriptor:{}}};
const env={python_version:'3.14.8',packages:{shapely:'2.1.2',rasterio:'1.4.4'}};
const response=data=>({ok:true,json:async()=>({status:200,data})});
const find=(v,text)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);
async function open(t,extras={}){const v=await domHarness();t.after(()=>v.cleanup());return {v,props:{project,contents,tasks:[],onChanged:()=>{},onClose:()=>{},...extras}};}

test('manual Python GIS preserves input order, exact code, confirms once and supports a fresh rerun',async t=>{
 const {v,props}=await open(t),calls=[];let created=0,tasks=[];
 globalThis.fetch=async(url,options)=>{assert.equal(url,'/api/geospace/request');const r=JSON.parse(options.body);calls.push(r);
  if(r.path.endsWith('/python/environment'))return response(env);
  if(r.path.endsWith('/confirm-python'))return response({});
  if(r.path.endsWith('/tasks')){const task={id:'task-'+(++created),status:'queued',request:r.body,execution:{confirmed:false,review_hash:'hash'}};tasks.push(task);return response(task);}
  throw Error(r.path);
 };
 await v.render(React.createElement(Dialog,props));
 assert.match(v.container.textContent,/Python 3.14.8/);assert.match(v.container.textContent,/2.1.2/);
 assert.equal(v.container.querySelectorAll('input[type="checkbox"]').length,1);
 await v.click(v.container.querySelector('input[type="checkbox"]'));
 assert.equal(v.container.querySelector('textarea').value,pythonExamples.report);
 await v.click(find(v,'运行已查看的脚本'));
 await v.render(React.createElement(Dialog,{...props,tasks:[...tasks]}));
 const create=calls.find(r=>r.path.endsWith('/tasks'));
 assert.deepEqual(create.body.input.inputs,[source]);assert.equal(create.body.input.code,pythonExamples.report);
 assert.deepEqual(calls.find(r=>r.path.endsWith('/confirm-python')).body,{review_hash:'hash'});
 assert.equal(v.container.querySelector('textarea').readOnly,true);
 await v.click(find(v,'＋ 新脚本'));await v.click(find(v,'运行已查看的脚本'));
 const submissions=calls.filter(r=>r.path.endsWith('/tasks'));
 assert.notEqual(submissions[0].body.request_key,submissions[1].body.request_key);
});

test('Agent script stays read-only until explicit review, reports errors and retains exact confirmation hash',async t=>{
 const task={id:'agent-task',status:'queued',request:{tool_id:'python.run',input:{code:'print("review this code")',inputs:[source],timeout:30,output_kind:'report'},output_name:'助手脚本'},execution:{confirmed:false,review_hash:'a'.repeat(64)}};
 let requests=[],fail=true;const {v,props}=await open(t,{tasks:[task],initialTaskId:task.id});
 globalThis.fetch=async(_url,options)=>{const r=JSON.parse(options.body);requests.push(r);if(r.path.endsWith('/python/environment'))return response(env);if(fail)return {ok:true,json:async()=>({status:409,data:{detail:'输入数据已经变化'}})};return response({});};
 await v.render(React.createElement(Dialog,props));
 assert.equal(requests.length,1);assert.equal(v.container.querySelector('textarea').value,task.request.input.code);
 assert.equal(v.container.querySelector('textarea').readOnly,true);assert.match(v.container.textContent,/0: 学校/);
 await v.click(find(v,'已查看代码，确认执行'));assert.match(v.container.querySelector('[role=alert]').textContent,/输入数据已经变化/);
 fail=false;await v.click(find(v,'已查看代码，确认执行'));
 const confirmations=requests.filter(r=>r.method==='POST');assert.equal(confirmations.length,2);
 assert.ok(confirmations.every(r=>r.path==='/v1/projects/project/tasks/agent-task/confirm-python'&&r.body.review_hash===task.execution.review_hash));
 await v.click(find(v,'取消'));assert.equal(requests.at(-1).path,'/v1/projects/project/tasks/agent-task/cancel');
});

test('historical Python outputs load the artifact and show reusable spatial result',async t=>{
 const task={id:'done',status:'succeeded',artifact_id:'artifact',output_layer_id:'result',request:{tool_id:'python.run',input:{code:'pass',inputs:[],timeout:30,output_kind:'vector'}},execution:{confirmed:true}};
 const {v,props}=await open(t,{tasks:[task],initialTaskId:task.id});
 globalThis.fetch=async(_url,options)=>response(JSON.parse(options.body).path.endsWith('/python/environment')?env:{type:'FeatureCollection',metadata:{python:{stdout:'已生成代表点： 3',stderr:'',python_version:'3.14.8'}}});
 await v.render(React.createElement(Dialog,props));
 assert.match(v.container.textContent,/已生成代表点： 3/);assert.match(v.container.textContent,/空间成果已加入当前工程/);
 assert.equal(find(v,'已查看代码，确认执行'),undefined);
});
