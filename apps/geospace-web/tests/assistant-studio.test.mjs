import test from 'node:test';
import assert from 'node:assert/strict';
import {createChatProjection} from '../src/chat-projection.mjs';
import {compileComponent,domHarness,React,act} from '../../../packages/gis-core/tests/helpers/react-dom.mjs';
const markdown={name:'native-markdown',setup(build){build.onResolve({filter:/^(react-markdown|remark-gfm)$/},a=>({path:a.path,namespace:'md'}));build.onLoad({filter:/.*/,namespace:'md'},()=>({contents:'export default function Markdown(){return null}'}));}};
const Assistant=await compileComponent(new URL('../src/StandaloneAssistant.tsx',import.meta.url),'StandaloneAssistant',[markdown]);
const project={id:'p',name:'教学工程',layers:[]},task={id:'t',project_id:'p',request:{tool_id:'vector.summary'},status:'succeeded'};
const row={task_id:'t',name:'样区统计',kind:'raster',status:'succeeded',tool_id:'raster.otsu',artifact_id:'a',metrics:[{label:'记录',value:2}]};
const table={columns:['group','count'],rows:[{group:'A',count:2},{group:'B',count:3}],total_rows:2,total_columns:2};
async function fixture(t,fetcher){
 const v=await domHarness();t.after(()=>v.cleanup());v.window.HTMLElement.prototype.scrollIntoView=()=>{};
 let source;const old=globalThis.EventSource;globalThis.EventSource=class{constructor(){source=this;}close(){}};t.after(()=>globalThis.EventSource=old);
 globalThis.fetch=async(url,opt)=>{const {path}=JSON.parse(opt.body);const data=await fetcher(path);return {ok:true,json:async()=>({status:200,data})};};
 await v.render(React.createElement(Assistant,{project}));
 const projection=createChatProjection({project_id:'p',session_id:'s',status:'idle',configured:false});
 const push=async()=>act(async()=>source.onmessage({data:JSON.stringify(projection.snapshot())}));
 return {...v,projection,push,emit:async value=>act(async()=>source.onmessage({data:JSON.stringify(value)})),byText:(selector,s)=>[...v.container.querySelectorAll(selector)].find(el=>el.textContent.includes(s))};
}
test('without a model, verified project catalog opens here; previews are bounded, links scoped and drafts retained',async t=>{
 const calls=[];const v=await fixture(t,path=>{calls.push(path);return path.endsWith('/t')?{project_id:'p',result:{...row,table_preview:table}}:{project_id:'p',results:[row],truncated:false};});
 await v.push();assert.equal(calls.length,0);
 await v.click(v.byText('button','规划一张专题图'));const draft=v.container.querySelector('textarea').value;assert.match(draft,/制图主题/);
 const tab=v.byText('[role=tab]','项目成果');await v.click(tab);
 assert.equal(tab.getAttribute('aria-selected'),'true');assert.match(v.container.querySelector('.gs-ai-result').textContent,/样区统计/);
 await v.click(v.byText('button','查看统计表与图表'));assert.equal(v.container.querySelectorAll('.gs-ai-sample tbody tr').length,2);
 assert.match(v.container.querySelector('.gs-ai-bars').textContent,/A2B3/);
 assert.equal(v.byText('.gs-ai-result a','完整报告').getAttribute('href'),'/?workspace=tasks&project=p&task=t&result=report');
 assert.deepEqual(calls,['/v1/projects/p/assistant-results','/v1/projects/p/assistant-results/t']);
 await v.click(v.byText('[role=tab]','对话'));assert.equal(v.container.querySelector('textarea').value,draft);
 assert.equal(v.container.querySelector('button[type="submit"][aria-label="发送"]').disabled,true);
});
test('actual tool-call/result projection correlates only exact current-project task, not prose or foreign/failed receipts',async t=>{
 const calls=[];const v=await fixture(t,path=>{calls.push(path);return {project_id:'p',result:{...row,status:'running',artifact_id:null}};});
 v.projection.event({seq:1,type:'tool/call',data:{callId:'x',name:'gis_run'}});
 v.projection.event({seq:2,type:'tool/result',data:{message:{toolCallId:'x',content:[{type:'text',text:JSON.stringify(task)}]}}});
 await v.push();const c=v.container.querySelector('.gs-ai-tool .gs-ai-result');assert.ok(c);assert.match(c.textContent,/计算中/);assert.doesNotMatch(c.textContent,/已完成|打开完整报告/);
 assert.deepEqual(calls,['/v1/projects/p/assistant-results/t']);
 v.projection.event({seq:3,type:'tool/call',data:{callId:'foreign',name:'gis_result'}});
 v.projection.event({seq:4,type:'tool/result',data:{message:{toolCallId:'foreign',content:[{type:'text',text:JSON.stringify({task:{...task,project_id:'other'}})}]}}});
 await v.push();assert.equal(v.container.querySelectorAll('.gs-ai-tool')[1].querySelector('.gs-ai-receipt'),null);
 await v.emit({...v.projection.snapshot(),project_id:'other',messages:[]});assert.equal(v.container.querySelectorAll('.gs-ai-tool').length,2);
});
test('project mismatch is retryable and never renders a foreign shelf row; keyboard arrows operate both tabs',async t=>{
 let wrong=true;const v=await fixture(t,()=>({project_id:wrong?'other':'p',results:wrong?[row]:[],truncated:false}));
 await v.push();const tab=v.byText('[role=tab]','对话');
 await v.event(tab,new v.window.KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));assert.ok(v.byText('[role=alert]','不匹配'));
 assert.equal(v.container.querySelector('.gs-ai-result'),null);wrong=false;await v.click(v.byText('button','重试'));assert.ok(v.byText('.gs-ai-empty','还没有分析成果'));
});
