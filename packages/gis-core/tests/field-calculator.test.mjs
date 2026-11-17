import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileComponent,domHarness,React,act,deferred} from './helpers/react-dom.mjs';
const Panel=await compileComponent(new URL('../src/workbench/FieldCalculator.tsx',import.meta.url),'FieldCalculator');
const Hook=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'useFeatureWorkspace');
const Table=await compileComponent(new URL('../src/workbench/AttributeTable.tsx',import.meta.url),'AttributeTable');
const FeaturePanel=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'FeatureWorkspace');
const button=(v,name)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===name);
const label=(v,name)=>v.container.querySelector('[aria-label="'+name+'"]');
async function select(v,name,value){const e=label(v,name);e.value=value;await v.event(e,new v.window.Event('change',{bubbles:true}));}
async function formula(v,text){const e=label(v,'字段计算表达式');Object.getOwnPropertyDescriptor(v.window.HTMLTextAreaElement.prototype,'value').set.call(e,text);await v.event(e,new v.window.Event('input',{bubbles:true}));}
const reply=data=>({ok:true,json:async()=>({data})});
function props(){const resource={kind:'dataset',id:'source',version:'v1'},geojson={type:'FeatureCollection',features:[{properties:{score:1,name:'a'}},{properties:{score:2,name:'b'}},{properties:{score:3,name:'c'}}]};return {action:{layerId:'l',resource:{...resource},indices:[0,2]},project:{id:'p',view:{mode:'2d'},layers:[{id:'l',name:'Source',visible:true,resource}]},contents:{l:{kind:'vector',geojson}},editing:false,onClose(){},onApplied(){}};}
test('calculator fixes selected positions, previews then applies only matching expression with stable key',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[],applied=[];globalThis.fetch=async(url,opts)=>{const r=JSON.parse(opts.body);calls.push(r);return reply({field:r.body.field,changed_count:2,rows:[{index:0,before:1,after:2},{index:2,before:3,after:6}]});};
 await v.render(React.createElement(Panel,{...props(),onApplied:r=>applied.push(r)}));await formula(v,'field("score") * 2');assert.equal(button(v,'保存批量修改').disabled,true);await v.click(button(v,'预览计算'));assert.deepEqual(calls[0].body.indices,[0,2]);assert.equal(calls[0].body.preview,true);assert.equal(button(v,'保存批量修改').disabled,false);
 await formula(v,'field("score") * 3');assert.equal(button(v,'保存批量修改').disabled,true);await v.click(button(v,'预览计算'));await v.click(button(v,'保存批量修改'));assert.equal(calls.at(-1).body.preview,false);assert.equal(calls.at(-1).body.request_key,calls.at(-2).body.request_key);assert.equal(applied.length,1);assert.match(v.container.textContent,/已保存字段/);
});
test('new field and fixed text assignments submit explicit types and whole-layer scope',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[];globalThis.fetch=async(url,opts)=>{const r=JSON.parse(opts.body);calls.push(r);return reply({changed_count:3,rows:[]});};
 await v.render(React.createElement(Panel,props()));await select(v,'字段操作','new');await v.setInput(label(v,'新增字段名'),'备注');await select(v,'计算结果类型','string');await select(v,'字段计算方式','constant');await v.setInput(label(v,'批量固定值'),'统一"文本');await select(v,'字段计算范围','all');await v.click(button(v,'预览计算'));
 assert.equal(calls[0].body.new_field,true);assert.equal(calls[0].body.field,'备注');assert.equal(calls[0].body.field_type,'string');assert.equal(calls[0].body.indices,null);assert.equal(calls[0].body.expression,JSON.stringify('统一"文本'));
 await v.setInput(label(v,'新增字段名'),'score');assert.equal(button(v,'预览计算').disabled,true);assert.match(v.container.textContent,/新增字段已存在/);
});
test('stale source and editing block calculations; network retries keep the request key',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const p=props(),calls=[];globalThis.fetch=async(url,opts)=>{calls.push(JSON.parse(opts.body));throw new Error('Offline');};
 await v.render(React.createElement(Panel,p));await formula(v,'1');await v.click(button(v,'预览计算'));await v.click(button(v,'预览计算'));assert.equal(calls[0].body.request_key,calls[1].body.request_key);
 await v.render(React.createElement(Panel,{...p,editing:true}));assert.equal(button(v,'预览计算').disabled,true);
 await v.render(React.createElement(Panel,{...p,project:{...p.project,layers:[{...p.project.layers[0],resource:{...p.action.resource,version:'v2'}}]}}));assert.equal(button(v,'预览计算').disabled,true);assert.match(v.container.textContent,/数据已变化/);
});
test('closing calculator discards late preview/apply responses',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const pending=deferred(),applied=[];globalThis.fetch=()=>pending.promise;
 await v.render(React.createElement(Panel,{...props(),onApplied:r=>applied.push(r)}));await formula(v,'1');await v.click(button(v,'预览计算'));await v.render(null);await act(async()=>pending.resolve(reply({changed_count:2,rows:[]})));assert.deepEqual(applied,[]);
});
test('opening calculator captures selected original indices/version and project switch resets it',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let state;const p=props();function Harness({project}){state=Hook({...p,project,activeLayerId:'l',onActive(){}});return null;}
 await v.render(React.createElement(Harness,{project:p.project}));await act(()=>state.selectLayer('l',[2,0]));await act(()=>state.openCalculation());const first=state.calculationAction;assert.deepEqual(first.indices,[2,0]);await act(()=>state.selectLayer('l',[1]));assert.deepEqual(first.indices,[2,0]);await act(()=>state.openCalculation());assert.deepEqual(state.calculationAction.indices,[1]);assert.notEqual(state.calculationAction.id,first.id);
 await v.render(React.createElement(Harness,{project:{...p.project,id:'other'}}));assert.equal(state.calculationAction,null);
});
test('attribute table exposes calculation and selected actions; map panel has no permanent button strip',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());globalThis.ResizeObserver=class{observe(){}disconnect(){}};t.after(()=>delete globalThis.ResizeObserver);const calls=[];
 await v.render(React.createElement(Table,{name:'Layer',kind:'vector',geojson:props().contents.l.geojson,selectedIndices:[2],onClose(){},onCalculate:()=>calls.push('calculate'),onExport:()=>calls.push('export'),onAnalyze:()=>calls.push('analyze')}));await v.click(button(v,'字段计算器 / 新增字段'));await v.click(button(v,'导出选中要素'));await v.click(button(v,'仅分析选中要素'));assert.deepEqual(calls,['calculate','export','analyze']);
 const p=props();function Harness(){const state=Hook({...p,onActive(){}});return React.createElement(FeaturePanel,{...p,state});}await v.render(React.createElement(Harness));assert.equal(v.container.querySelector('[role="toolbar"]'),null);
 const workbench=readFileSync(new URL('../src/workbench/Workbench.tsx',import.meta.url),'utf8');assert.match(workbench,/<WorkbenchMenu label="选择与编辑"><FeatureCommands/);
});
