import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';
const Panel=await compileComponent(new URL('../src/workbench/AttributeSelectionPanel.tsx',import.meta.url),'AttributeSelectionPanel');
const Hook=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'useFeatureWorkspace');
const Commands=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'FeatureCommands');
const FeaturePanel=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'FeatureWorkspace');
const Table=await compileComponent(new URL('../src/workbench/AttributeTable.tsx',import.meta.url),'AttributeTable');
const button=(v,name)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===name);
const byLabel=(v,label)=>v.container.querySelector(`[aria-label="${label}"]`);
async function select(v,label,value){const element=byLabel(v,label);element.value=value;await v.event(element,new v.window.Event('change',{bubbles:true}));}
async function field(v,index,name){const element=byLabel(v,`条件 ${index} 字段`);await select(v,`条件 ${index} 字段`,[...element.options].find(o=>o.textContent===name).value);}
function props(){return {project:{id:'p',view:{mode:'2d'},layers:[{id:'a',visible:true,name:'要素A',resource:{kind:'dataset',id:'r',version:'v'}},{id:'b',visible:true,name:'要素B',resource:{kind:'dataset',id:'s',version:'v'}},{id:'raster',visible:true,name:'影像',resource:{kind:'raster',id:'r',version:'v'}}]},contents:{a:{kind:'vector',geojson:{type:'FeatureCollection',features:[{id:'same',properties:{score:73,name:'验收点',enabled:true}},{id:'same',properties:{score:1,name:'验收线',enabled:false}},{properties:{score:1,name:null}}]}},b:{kind:'vector',geojson:{type:'FeatureCollection',features:[{properties:{other:3}}]}},raster:{kind:'raster'}},selection:[],activeLayerId:'a',editing:false,onApply(){},onClose(){},onTable(){}};}
test('builder infers numeric fields, combines conditions and submits original indices',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[];await v.render(React.createElement(Panel,{...props(),onApply:(...args)=>calls.push(args)}));
 await field(v,1,'score');assert.equal(byLabel(v,'条件 1 值类型').value,'number');await select(v,'条件 1 运算符','gte');await v.setInput(byLabel(v,'条件 1 比较值'),'1');
 await v.click(button(v,'添加条件'));await field(v,2,'name');await select(v,'条件 2 运算符','contains');await v.setInput(byLabel(v,'条件 2 比较值'),'验收');
 await v.click(button(v,'应用'));assert.deepEqual(calls,[['a',[0,1]]]);assert.match(v.container.textContent,/已应用：当前图层选中 2/);
 assert.match(byLabel(v,'属性选择表达式预览').value,/AND/);
 assert.equal(v.container.querySelector('.gs-query-result').closest('.gs-tool-fields'),null,'result count stays outside the scrolling form');
 await select(v,'条件关系','or');assert.match(byLabel(v,'属性选择表达式预览').value,/OR/);
});
test('unique values retain types and can be appended into an IN list',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[];await v.render(React.createElement(Panel,{...props(),onApply:(...args)=>calls.push(args)}));
 await field(v,1,'score');await v.click(button(v,'获取唯一值'));await select(v,'条件 1 唯一值','73');assert.equal(byLabel(v,'条件 1 比较值').value,'73');
 await v.click(button(v,'应用'));assert.deepEqual(calls.at(-1),['a',[0]]);
 await select(v,'条件 1 运算符','in');await select(v,'条件 1 唯一值','1');await select(v,'条件 1 唯一值','73');assert.equal(byLabel(v,'条件 1 比较值').value,'[1,73]');
 await v.click(button(v,'应用'));assert.deepEqual(calls.at(-1),['a',[0,1,2]]);
});
test('SQL mode validates grammar, supports grouped clauses and never executes invalid text',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[];await v.render(React.createElement(Panel,{...props(),onApply:(...args)=>calls.push(args)}));await v.click(button(v,'SQL 输入'));
 const area=byLabel(v,'属性选择 SQL');const fill=async value=>{Object.getOwnPropertyDescriptor(v.window.HTMLTextAreaElement.prototype,'value').set.call(area,value);await v.event(area,new v.window.Event('input',{bubbles:true}));};
 await fill('"score" = 73 OR ("enabled" = FALSE AND "name" IS NOT NULL)');await v.click(button(v,'验证表达式'));await v.click(button(v,'应用'));assert.deepEqual(calls,[['a',[0,1]]]);
 await fill('"score" = 1; delete');assert.equal(button(v,'应用').disabled,true);assert.match(v.container.querySelector('[role=alert]').textContent,/无法识别/);assert.equal(calls.length,1);
});
test('selection methods preserve other layers and additive application is idempotent',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let state;const p=props();
 function Harness(){state=Hook({...p,onActive(){},onRefresh(){},onAgent(){}});return React.createElement(Panel,{...p,selection:state.selection,onApply:state.selectLayer});}
 await v.render(React.createElement(Harness));await act(()=>state.select([{layerId:'b',index:0},{layerId:'a',index:0}]));await field(v,1,'score');await v.setInput(byLabel(v,'条件 1 比较值'),'1');
 await select(v,'属性选取方式','add');await v.click(button(v,'应用'));await v.click(button(v,'应用'));assert.deepEqual(state.selection.map(h=>[h.layerId,h.index]),[['b',0],['a',0],['a',1],['a',2]]);
 await select(v,'属性选取方式','subset');await v.click(button(v,'应用'));assert.deepEqual(state.selection.map(h=>[h.layerId,h.index]),[['b',0],['a',1],['a',2]]);
 await select(v,'属性选取方式','remove');await v.click(button(v,'应用'));assert.deepEqual(state.selection.map(h=>[h.layerId,h.index]),[['b',0]]);
 await select(v,'属性选取方式','switch');await v.click(button(v,'应用'));assert.equal(state.selection.length,4);
 await select(v,'属性选取方式','clear');await v.click(button(v,'应用'));assert.deepEqual(state.selection.map(h=>[h.layerId,h.index]),[['b',0]]);
});
test('inversion, no-match clearing, confirm-close and editing lock behave consistently',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[],closed=[],p=props();await v.render(React.createElement(Panel,{...p,onApply:(...args)=>calls.push(args),onClose:()=>closed.push(true)}));
 await field(v,1,'score');await v.setInput(byLabel(v,'条件 1 比较值'),'999');await v.click(button(v,'应用'));assert.deepEqual(calls.at(-1),['a',[]]);
 await v.click(v.container.querySelector('input[type=checkbox]'));await v.click(button(v,'确定'));assert.deepEqual(calls.at(-1),['a',[0,1,2]]);assert.equal(closed.length,1);
 await v.render(React.createElement(Panel,{...p,editing:true}));assert.equal(button(v,'应用').disabled,true);assert.match(v.container.textContent,/编辑期间锁定选择/);
});
test('input switching resets conditions, table targets chosen layer, raster and hidden layers are excluded',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const tables=[],p=props();await v.render(React.createElement(Panel,{...p,onTable:id=>tables.push(id)}));assert.equal(byLabel(v,'属性选取输入图层').options.length,2);
 await field(v,1,'score');await v.setInput(byLabel(v,'条件 1 比较值'),'73');await select(v,'属性选取输入图层','b');assert.equal(byLabel(v,'条件 1 字段').value,'');assert.ok(!byLabel(v,'条件 1 字段').textContent.includes('score'));
 await v.click(button(v,'属性表'));assert.deepEqual(tables,['b']);
 await v.render(React.createElement(Panel,{...p,project:{...p.project,layers:p.project.layers.map(l=>({...l,visible:false}))}}));assert.equal(button(v,'应用').disabled,true);assert.match(v.container.textContent,/没有可用的矢量图层/);
});
test('resource update resets expression drafts and all entry points share panel state',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let state;const p=props();
 function Harness({project}){state=Hook({...p,project,onActive(){},onRefresh(){},onAgent(){}});return React.createElement(React.Fragment,null,React.createElement(Commands,{state,project,onTable(){}}),React.createElement(FeaturePanel,{state,project,contents:p.contents,activeLayerId:'a',onTable(){}}));}
 await v.render(React.createElement(Harness,{project:p.project}));await v.click(button(v,'按属性选取'));assert.equal(state.queryOpen,true);
 await act(()=>state.setQueryOpen(false));await act(()=>state.openContext({x:10,y:10,hits:[]}));await v.click([...v.container.querySelectorAll('[role=menuitem]')].find(b=>b.textContent==='按属性选取'));assert.equal(state.queryOpen,true);assert.equal(state.context,null);
 await v.render(React.createElement(Harness,{project:{...p.project,id:'next'}}));assert.equal(state.queryOpen,false);
 await v.render(React.createElement(Panel,p));await field(v,1,'score');
 await v.render(React.createElement(Panel,{...p,project:{...p.project,layers:p.project.layers.map(l=>({...l,resource:{...l.resource,version:'v2'}}))}}));assert.equal(byLabel(v,'条件 1 字段').value,'');
});
test('attribute table entry opens the dedicated panel and respects editing lock',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const old=globalThis.ResizeObserver;globalThis.ResizeObserver=class{observe(){}disconnect(){}};t.after(()=>globalThis.ResizeObserver=old);let opened=0;
 const p={name:'test',kind:'vector',geojson:props().contents.a.geojson,onClose(){},onQuery:()=>opened++};await v.render(React.createElement(Table,p));await v.click(button(v,'按属性选取'));assert.equal(opened,1);
 await v.render(React.createElement(Table,{...p,selectionDisabled:true}));assert.equal(button(v,'按属性选取').disabled,true);
});
