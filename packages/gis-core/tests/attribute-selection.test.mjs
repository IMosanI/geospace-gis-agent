import test from 'node:test';
import assert from 'node:assert/strict';
import {selectAttributeRange} from '../src/workbench/attributeTable.mjs';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';

const Table=await compileComponent(new URL('../src/workbench/AttributeTable.tsx',import.meta.url),'AttributeTable');
const FeatureHook=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'useFeatureWorkspace');
const collection=(count=3)=>({type:'FeatureCollection',features:Array.from({length:count},(_,index)=>({type:'Feature',id:'duplicate',geometry:{type:'Point',coordinates:[114+index*.001,26]},properties:{score:count-index,name:'row '+index}}))});
const button=(v,name)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===name);
const row=(v,index)=>v.container.querySelector(`[aria-label="选择要素 ${index+1}"]`).closest('tr');
const checked=v=>[...v.container.querySelectorAll('tbody input:checked')].map(input=>Number(input.getAttribute('aria-label').split(' ').at(-1))-1);
async function harness(t){
 const v=await domHarness(),saved=globalThis.ResizeObserver;globalThis.ResizeObserver=class{observe(){}disconnect(){}};
 t.after(async()=>{await v.cleanup();globalThis.ResizeObserver=saved;});return v;
}

test('range follows displayed order, retains original indices and includes hidden virtual rows',()=>{
 const order=Array.from({length:1000},(_,index)=>999-index);
 assert.deepEqual(selectAttributeRange(order,[2],999,995),[999,998,997,996,995]);
 assert.deepEqual(selectAttributeRange([2,0,1],[3],2,0,true),[3,2,0]);
 assert.deepEqual(selectAttributeRange([2,0],[1],1,0),[0]);
 assert.deepEqual(selectAttributeRange([2,0],[1],2,5),[1]);
});

test('sorted row, checkbox, Ctrl and Shift actions select original records without double toggles',async t=>{
 const v=await harness(t);let selected=[],calls=0;
 function Harness(){const [value,setValue]=React.useState([]);selected=value;return React.createElement(Table,{name:'test',kind:'vector',geojson:data,onClose(){},selectedIndices:value,onSelectionChange:next=>{calls++;setValue(next);}});}
 const data=collection();await v.render(React.createElement(Harness));
 await v.click(button(v,'score ↕'));assert.deepEqual([...v.container.querySelectorAll('tbody tr')].map(tr=>tr.querySelector('td button').textContent),['3','2','1']);
 await v.click(row(v,2).querySelectorAll('td')[1]);assert.deepEqual(selected,[2]);
 await v.event(row(v,0).querySelectorAll('td')[1],new v.window.MouseEvent('click',{bubbles:true,ctrlKey:true}));assert.deepEqual(selected,[2,0]);
 await v.click(v.container.querySelector('[aria-label="选择要素 1"]'));assert.deepEqual(selected,[2]);assert.equal(calls,3);
 await v.click(v.container.querySelector('[aria-label="选取原始要素 3"]'));
 await v.event(row(v,0).querySelectorAll('td')[1],new v.window.MouseEvent('click',{bubbles:true,shiftKey:true}));assert.deepEqual(selected,[2,1,0]);
 assert.deepEqual(checked(v),[2,1,0]);
});

test('bulk selection spans all records, keeps virtual rendering bounded, and header reports mixed state',async t=>{
 const v=await harness(t);let selected;
 const data=collection(20000);
 function Harness(){const [value,setValue]=React.useState([0]);selected=value;return React.createElement(Table,{name:'large',kind:'vector',geojson:data,onClose(){},selectedIndices:value,onSelectionChange:setValue});}
 await v.render(React.createElement(Harness));const header=v.container.querySelector('[aria-label="选择表中全部要素"]');assert.equal(header.indeterminate,true);
 await v.click(button(v,'全选'));assert.equal(selected.length,20000);assert.equal(selected.at(-1),19999);assert.ok(v.container.querySelectorAll('tbody input').length<30);assert.equal(header.checked,true);assert.equal(header.indeterminate,false);
 await v.click(button(v,'反选'));assert.deepEqual(selected,[]);assert.equal(header.checked,false);
 await v.click(header);assert.equal(selected.length,20000);
 await v.click(header);assert.deepEqual(selected,[]);
});

test('selected-only view follows map updates and clearing recovers cleanly from scrolled data',async t=>{
 const v=await harness(t);let setSelection,selected;
 const data=collection(1000);
 function Harness(){const [value,setValue]=React.useState([0,998]);setSelection=setValue;selected=value;return React.createElement(Table,{name:'test',kind:'vector',geojson:data,onClose(){},selectedIndices:value,onSelectionChange:setValue});}
 await v.render(React.createElement(Harness));
 const viewport=v.container.querySelector('.gs-attribute-viewport');viewport.scrollTop=20000;await v.event(viewport,new v.window.Event('scroll',{bubbles:true}));
 await v.click(button(v,'仅显示选中要素'));assert.equal(viewport.scrollTop,0);assert.deepEqual(checked(v),[0,998]);assert.equal(v.container.querySelector('table').getAttribute('aria-rowcount'),'3');
 await act(()=>setSelection([3]));assert.deepEqual(checked(v),[3]);assert.match(v.container.querySelector('[role="status"]').textContent,/已选择 1 \/ 1000/);
 await v.click(button(v,'反选'));assert.equal(selected.length,999);assert.ok(!selected.includes(3));
 await v.click(button(v,'清除选择'));assert.equal(v.container.querySelectorAll('tbody input').length,0);assert.match(v.container.textContent,/当前没有选中的要素/);
 await v.click(button(v,'仅显示选中要素'));assert.ok(v.container.querySelectorAll('tbody input').length>0);
});

test('keyboard checkbox and original-index button participate in controlled selection',async t=>{
 const v=await harness(t);let selected;
 function Harness(){const [value,setValue]=React.useState([]);selected=value;return React.createElement(Table,{name:'test',kind:'vector',geojson:data,onClose(){},selectedIndices:value,onSelectionChange:setValue});}
 const data=collection();await v.render(React.createElement(Harness));
 // Native keyboard activation dispatches click; no synthetic row-key handler needed.
 await v.event(v.container.querySelector('[aria-label="选择要素 2"]'),new v.window.MouseEvent('click',{bubbles:true,detail:0}));assert.deepEqual(selected,[1]);
 await v.click(v.container.querySelector('[aria-label="选取原始要素 1"]'));assert.deepEqual(selected,[0]);
});

test('editing locks all selection actions while allowing selected-only inspection',async t=>{
 const v=await harness(t);const calls=[];
 await v.render(React.createElement(Table,{name:'test',kind:'vector',geojson:collection(),onClose(){},selectedIndices:[0],onSelectionChange:next=>calls.push(next),selectionDisabled:true}));
 for(const name of ['全选','反选','清除选择'])assert.equal(button(v,name).disabled,true);
 assert.equal(v.container.querySelector('[aria-label="选择要素 2"]').disabled,true);
 await v.click(row(v,1).querySelectorAll('td')[1]);assert.deepEqual(calls,[]);
 await v.click(button(v,'仅显示选中要素'));assert.deepEqual(checked(v),[0]);assert.match(v.container.textContent,/编辑期间锁定选择/);
});

test('layer selection preserves other layers, validates indices and is fenced by edit/resource/project state',async t=>{
 const v=await harness(t);let state;
 const resource={kind:'dataset',id:'d',version:'v1'},layers=[{id:'a',visible:true,resource},{id:'b',visible:true,resource}],contents={a:{geojson:collection()},b:{geojson:collection()}};
 function Harness({project}){state=FeatureHook({project,contents,activeLayerId:'a',onActive(){},onRefresh(){},onAgent(){}});return React.createElement(Table,{name:'a',geojson:contents.a.geojson,kind:'vector',onClose(){},selectedIndices:state.selection.filter(h=>h.layerId==='a').map(h=>h.index),onSelectionChange:indices=>state.selectLayer('a',indices),selectionDisabled:!!state.edit});}
 const project={id:'p',layers};await v.render(React.createElement(Harness,{project}));
 await act(()=>state.select([{layerId:'b',index:1}]));await v.click(button(v,'全选'));assert.equal(state.selection.length,4);assert.equal(state.selection[0].layerId,'b');assert.ok(state.selection.every(h=>h.version==='v1'));
 await v.click(button(v,'清除选择'));assert.deepEqual(state.selection.map(h=>[h.layerId,h.index]),[['b',1]]);
 await act(()=>state.selectLayer('a',[1,1,-1,9,1.2]));assert.deepEqual(state.selection.map(h=>[h.layerId,h.index]),[['b',1],['a',1]]);
 await act(()=>state.beginEdit());const locked=state.selection;await act(()=>state.selectLayer('a',[0]));assert.equal(state.selection,locked);
 await act(()=>state.cancel());await act(()=>state.selectLayer('a',[2]));
 await v.render(React.createElement(Harness,{project:{...project,layers:layers.map(l=>l.id==='a'?{...l,resource:{...resource,version:'v2'}}:l)}}));assert.ok(state.selection.every(h=>h.layerId!=='a'));
 await v.render(React.createElement(Harness,{project:{...project,id:'new'}}));assert.deepEqual(state.selection,[]);
});

test('new resource resets selected-only and range anchor; empty and raster tables do not offer invalid actions',async t=>{
 const v=await harness(t),calls=[];
 const props={name:'test',kind:'vector',onClose(){},selectedIndices:[0],onSelectionChange:next=>calls.push(next)};
 await v.render(React.createElement(Table,{...props,geojson:collection()}));await v.click(button(v,'仅显示选中要素'));
 await v.render(React.createElement(Table,{...props,selectedIndices:[],geojson:collection(0)}));assert.equal(button(v,'仅显示选中要素').getAttribute('aria-pressed'),'false');assert.equal(button(v,'全选').disabled,true);assert.match(v.container.textContent,/图层没有要素/);
 await v.render(React.createElement(Table,{...props,kind:'raster',geojson:null}));assert.equal(v.container.querySelector('[aria-label="属性表要素选择"]'),null);
});
