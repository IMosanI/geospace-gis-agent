import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act,deferred} from './helpers/react-dom.mjs';
import {parseCell,retainedSelection,recordAttributeTransition} from '../src/workbench/attributeEditing.mjs';
import {validateCall} from '../src/gateway.mjs';
const Table=await compileComponent(new URL('../src/workbench/AttributeTable.tsx',import.meta.url),'AttributeTable');
const Hook=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'useFeatureWorkspace');
const Editing=await compileComponent(new URL('../src/workbench/useAttributeEditing.ts',import.meta.url),'useAttributeEditing');
const reply=data=>({ok:true,json:async()=>({data})});
const resource=version=>({kind:'dataset',id:'r'+version,version});
const fc=()=>({type:'FeatureCollection',features:[1,2,3].map(score=>({type:'Feature',id:'duplicate',properties:{score,name:'n'+score},geometry:{type:'Point',coordinates:[115,26]}}))});
const button=(v,name)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===name);
const label=(v,name)=>v.container.querySelector('[aria-label="'+name+'"]');
test('authenticated gateway allows only the scoped attribute history and mutation routes',()=>{
 assert.ok(validateCall({method:'GET',path:'/v1/projects/p/layers/l/attribute-history'}));
 assert.ok(validateCall({method:'POST',path:'/v1/projects/p/layers/l/attributes',body:{operation:'undo'}}));
 assert.throws(()=>validateCall({method:'GET',path:'/v1/projects/p/layers/l/attributes'}));
});
async function setup(t){const v=await domHarness();const old=globalThis.ResizeObserver;globalThis.ResizeObserver=class{observe(){}disconnect(){}};t.after(async()=>{await v.cleanup();globalThis.ResizeObserver=old;});return v;}
async function select(v,name,value){const e=label(v,name);e.value=value;await v.event(e,new v.window.Event('change',{bubbles:true}));}

test('sorted cell editing uses original positions and preserves multi-selection on an already selected cell',async t=>{
 const v=await setup(t),calls=[],selections=[];const data=fc();await v.render(React.createElement(Table,{name:'Layer',geojson:data,kind:'vector',resourceKey:'v1',selectedIndices:[0,2],onSelectionChange:indices=>selections.push(indices),onAttributeEdit:async operation=>calls.push(operation),onClose(){}}));
 await v.click(button(v,'score ↕'));await v.click(button(v,'score ↑'));
 const cell=label(v,'原始要素 3 字段 score');await v.click(cell);assert.deepEqual(selections,[]);await v.event(cell,new v.window.MouseEvent('dblclick',{bubbles:true}));assert.equal(label(v,'单元格新值').value,'3');
 await v.setInput(label(v,'单元格新值'),'73');await v.event(label(v,'单元格新值'),new v.window.KeyboardEvent('keydown',{bubbles:true,key:'Enter'}));
 assert.deepEqual(calls,[{operation:'cell',index:2,field:'score',value:73}]);assert.equal(data.features[2].properties.score,3);
});
test('inline invalid number is retained without submission, escape cancels, and resource changes drop drafts',async t=>{
 const v=await setup(t),calls=[],p={name:'Layer',geojson:fc(),kind:'vector',resourceKey:'v1',onAttributeEdit:async op=>calls.push(op),onClose(){}};
 await v.render(React.createElement(Table,p));const cell=label(v,'原始要素 1 字段 score');await v.event(cell,new v.window.MouseEvent('dblclick',{bubbles:true}));await v.setInput(label(v,'单元格新值'),'bad');await v.click(label(v,'保存单元格'));assert.deepEqual(calls,[]);assert.match(v.container.textContent,/有限数值/);
 await v.event(label(v,'单元格新值'),new v.window.KeyboardEvent('keydown',{bubbles:true,key:'Escape'}));assert.equal(label(v,'单元格新值'),null);
 await v.event(cell,new v.window.MouseEvent('dblclick',{bubbles:true}));await v.render(React.createElement(Table,{...p,resourceKey:'v2'}));assert.equal(label(v,'单元格新值'),null);
});
test('Tab saves and advances within the same original feature after sorting',async t=>{
 const v=await setup(t),calls=[];
 await v.render(React.createElement(Table,{
  name:'Layer',geojson:fc(),kind:'vector',resourceKey:'v1',selectedIndices:[1,2],
  onAttributeEdit:async operation=>{calls.push(operation);},onClose(){}
 }));
 await v.click(button(v,'score ↕'));await v.click(button(v,'score ↑'));
 const score=label(v,'原始要素 3 字段 score'),name=label(v,'原始要素 3 字段 name');
 await v.event(score,new v.window.MouseEvent('dblclick',{bubbles:true}));
 const key=shiftKey=>new v.window.KeyboardEvent('keydown',{bubbles:true,key:'Tab',shiftKey});
 await v.setInput(label(v,'单元格新值'),'bad');
 await v.event(label(v,'单元格新值'),key(false));assert.deepEqual(calls,[]);
 assert.ok(score.contains(document.activeElement));
 await v.setInput(label(v,'单元格新值'),'73');
 await v.event(label(v,'单元格新值'),key(false));assert.ok(name.contains(document.activeElement));
 await v.setInput(label(v,'单元格新值'),'编辑过');
 await v.event(label(v,'单元格新值'),key(true));assert.ok(score.contains(document.activeElement));
 assert.deepEqual(calls,[{operation:'cell',index:2,field:'score',value:73},{operation:'cell',index:2,field:'name',value:'编辑过'}]);
 assert.equal(v.container.querySelectorAll('tbody tr[aria-selected=true]').length,2);
});
test('explicit NULL boolean and JSON values preserve types',()=>{
 assert.equal(parseCell('string',''), '');assert.equal(parseCell('null',''),null);assert.equal(parseCell('boolean','false'),false);assert.equal(parseCell('number','0'),0);assert.deepEqual(parseCell('json','{"a":[true,null]}'),{a:[true,null]});
 assert.throws(()=>parseCell('number',''));assert.throws(()=>parseCell('number','Infinity'));assert.throws(()=>parseCell('boolean','0'));assert.throws(()=>parseCell('json','{bad}'));
});
test('field management and undo redo submit explicit operations; selected-only view survives data updates',async t=>{
 const v=await setup(t),calls=[],p={name:'Layer',geojson:fc(),kind:'vector',resourceKey:'v1',selectedIndices:[0,2],onAttributeEdit:async op=>calls.push(op),editHistory:{can_undo:true,can_redo:true},onClose(){}};
 await v.render(React.createElement(Table,p));await v.click(button(v,'仅显示选中要素'));await v.click(button(v,'管理字段'));await select(v,'管理的字段','score');await v.setInput(label(v,'字段新名称'),'分值');await v.click(button(v,'重命名字段'));await v.click(button(v,'删除字段'));await v.click(button(v,'撤销属性修改'));await v.click(button(v,'重做属性修改'));
 assert.deepEqual(calls,[{operation:'rename',field:'score',name:'分值'},{operation:'delete',field:'score'},{operation:'undo'},{operation:'redo'}]);
 await v.render(React.createElement(Table,{...p,geojson:fc(),resourceKey:'v2'}));assert.equal(button(v,'仅显示选中要素').getAttribute('aria-pressed'),'true');assert.equal(v.container.querySelectorAll('tbody tr[aria-selected=true]').length,2);
});
test('attribute changes remap selection including a poll that arrives before the mutation response',async t=>{
 const v=await setup(t);let state;const p={id:'p',view:{mode:'2d'},layers:[{id:'l',visible:true,resource:resource('1')}]},contents={l:{kind:'vector',geojson:fc()}};
 function Harness({project}){state=Hook({project,contents,activeLayerId:'l',onActive(){},onRefresh:async()=>{}});return null;}
 await v.render(React.createElement(Harness,{project:p}));await act(()=>state.selectLayer('l',[0,2]));let token;await act(()=>{token=state.beginAttributes('p','l',resource('1'));});
 const next={...p,layers:[{...p.layers[0],resource:resource('2')}]};await v.render(React.createElement(Harness,{project:next}));assert.deepEqual(state.selection.map(h=>h.index),[0,2]);
 await act(()=>state.acceptAttributes({project_id:'p',layer_id:'l',previous_resource:resource('1'),resource:resource('2'),preserve_selection:true}));await act(()=>state.finishAttributes(token));assert.deepEqual(state.selection.map(h=>h.version),['2','2']);
 await v.render(React.createElement(Harness,{project:{...p,layers:[{...p.layers[0],resource:resource('external')}]}}));assert.deepEqual(state.selection,[]);
});
test('retention composes rapid edits, undo and redo but never carries selections across projects or external edits',()=>{
 const transitions=new Map(),p={id:'p',layers:[{id:'l',visible:true,resource:resource('3')}]},contents={l:{geojson:fc()}},hits=[{layerId:'l',index:2,version:'1'}];
 for(const [a,b] of [['1','2'],['2','3']])recordAttributeTransition(transitions,{layer_id:'l',previous_resource:resource(a),resource:resource(b),preserve_selection:true});
 assert.deepEqual(retainedSelection(hits,p,contents,transitions),[{layerId:'l',index:2,version:'3'}]);
 recordAttributeTransition(transitions,{layer_id:'l',previous_resource:resource('3'),resource:resource('2'),preserve_selection:true});p.layers[0].resource=resource('2');assert.equal(retainedSelection([{...hits[0],version:'3'}],p,contents,transitions)[0].version,'2');
 p.layers[0].resource=resource('external');assert.deepEqual(retainedSelection(hits,p,contents,transitions),[]);
 assert.deepEqual(retainedSelection(hits,{...p,id:'other'},contents,new Map(),new Map([['token',{projectId:'p',layerId:'l',resource:resource('1')}]])),[]);
});
test('attribute editing hook retries idempotently, loads history and ignores a late reply after switching projects',async t=>{
 const v=await setup(t),calls=[],applied=[];let state;const pending=deferred(),p={projectId:'p',layer:{id:'l',resource:resource('1')},enabled:true,editing:false,onApplied:r=>applied.push(r)};
 globalThis.fetch=async(url,opts)=>{const r=JSON.parse(opts.body);if(r.method==='GET')return reply({resource:resource('1'),can_undo:true});calls.push(r);if(calls.length<3)throw new Error('Offline');return pending.promise;};
 function Harness(props){state=Editing(props);return null;}await v.render(React.createElement(Harness,p));assert.ok(state.history.can_undo);
 for(let i=0;i<2;i++)await act(async()=>{await assert.rejects(state.apply({operation:'undo'}),/Offline/);});assert.equal(calls[0].body.request_key,calls[1].body.request_key);
 let operation;await act(()=>{operation=state.apply({operation:'undo'});});await v.render(React.createElement(Harness,{...p,projectId:'other'}));await act(async()=>{pending.resolve(reply({project_id:'p',layer_id:'l',resource:resource('0')}));await operation;});assert.deepEqual(applied,[]);
});
