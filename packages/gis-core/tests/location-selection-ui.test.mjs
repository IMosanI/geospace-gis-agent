import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';
import {executeSpatialSelection} from '../src/processing/spatial-selection.mjs';
const Panel=await compileComponent(new URL('../src/workbench/LocationSelectionPanel.tsx',import.meta.url),'LocationSelectionPanel');
const Hook=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'useFeatureWorkspace');
const Commands=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'FeatureCommands');
const FeaturePanel=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'FeatureWorkspace');
const Table=await compileComponent(new URL('../src/workbench/AttributeTable.tsx',import.meta.url),'AttributeTable');
const button=(v,name)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===name);
const label=(v,name)=>v.container.querySelector(`[aria-label="${name}"]`);
async function select(v,name,value){const input=label(v,name);input.value=value;await v.event(input,new v.window.Event('change',{bubbles:true}));}
const feature=geometry=>({type:'Feature',id:'same',properties:{name:'preserved'},geometry});
const fc=geometries=>({type:'FeatureCollection',features:geometries.map(feature)});
function props(){return {project:{id:'p',view:{mode:'2d'},layers:[{id:'a',name:'目标点',visible:true,resource:{kind:'dataset',id:'r',version:'v'}},{id:'b',name:'选择区',visible:true,resource:{kind:'dataset',id:'s',version:'v'}},{id:'raster',name:'影像',visible:true,resource:{kind:'raster',id:'r',version:'v'}}]},contents:{a:{kind:'vector',geojson:fc([{type:'Point',coordinates:[1,1]},{type:'Point',coordinates:[0,1]},{type:'Point',coordinates:[3,1]},null])},b:{kind:'vector',geojson:fc([{type:'Polygon',coordinates:[[[0,0],[2,0],[2,2],[0,2],[0,0]]]}])},raster:{kind:'raster'}},selection:[],activeLayerId:'a',editing:false,onApply(){},onClose(){},onTable(){}};}
async function setup(t,{defer=false}={}){
 const v=await domHarness(),saved=globalThis.Worker,resize=globalThis.ResizeObserver,workers=[];
 globalThis.ResizeObserver=class{observe(){}disconnect(){}};
 globalThis.Worker=class{
  constructor(){workers.push(this);}
  postMessage(payload){this.payload=payload;if(!defer)queueMicrotask(()=>this.finish());}
  finish(){try{this.onmessage({data:{result:executeSpatialSelection(this.payload)}});}catch(error){this.onmessage({data:{error:error.message}});}}
  terminate(){this.terminated=true;}
 };
 t.after(async()=>{await v.cleanup();globalThis.Worker=saved;globalThis.ResizeObserver=resize;});return {...v,workers};
}
test('preview does not select, then apply synchronizes the shared table and preserves other layers',async t=>{
 const v=await setup(t);let state;const p=props();
 function Harness(){state=Hook({...p,onActive(){},onRefresh(){},onAgent(){}});return React.createElement(React.Fragment,null,React.createElement(Panel,{...p,selection:state.selection,onApply:state.selectLayer}),React.createElement(Table,{name:'目标点',kind:'vector',geojson:p.contents.a.geojson,selectedIndices:state.selection.filter(h=>h.layerId==='a').map(h=>h.index),onSelectionChange:indices=>state.selectLayer('a',indices),onClose(){}}));}
 await v.render(React.createElement(Harness));await act(()=>state.select([{layerId:'b',index:0},{layerId:'a',index:2}]));
 await v.click(button(v,'预览'));assert.deepEqual(state.selection.map(h=>[h.layerId,h.index]),[['b',0],['a',2]]);assert.match(v.container.querySelector('.gs-query-result').textContent,/匹配 2/);
 assert.equal(v.container.querySelector('.gs-query-result').closest('.gs-tool-fields'),null);
 await v.click(button(v,'应用'));assert.deepEqual(state.selection.map(h=>[h.layerId,h.index]),[['b',0],['a',0],['a',1]]);
 assert.deepEqual([...v.container.querySelectorAll('tbody input:checked')].map(input=>input.getAttribute('aria-label')),['选择要素 1','选择要素 2']);
 assert.equal(v.workers.length,1,'apply reuses the valid preview');assert.equal(v.workers[0].payload.target.features[0].properties,null);
});
test('contains reverses input/source direction; inversion excludes null geometries',async t=>{
 const v=await setup(t),calls=[],p=props();await v.render(React.createElement(Panel,{...p,onApply:(...args)=>calls.push(args)}));
 await select(v,'空间关系','within_clementini');await v.click(button(v,'应用'));assert.deepEqual(calls.at(-1),['a',[0]]);
 // Select the explicit inverse control independently of same-layer exclusion.
 const inverse=[...v.container.querySelectorAll('input[type=checkbox]')].find(input=>input.parentElement.textContent.includes('反转空间关系'));
 if(!inverse.checked)await v.click(inverse);
 await v.click(button(v,'应用'));assert.deepEqual(calls.at(-1),['a',[1,2]]);
 await v.click(inverse);await select(v,'位置选取输入图层','b');await select(v,'位置选取选择图层','a');await select(v,'空间关系','contains');await v.click(button(v,'应用'));assert.deepEqual(calls.at(-1),['b',[0]]);
});
test('selected source scope never falls back to all and same-layer exclusion keeps coincident records',async t=>{
 const v=await setup(t),calls=[],p=props();await v.render(React.createElement(Panel,{...p,onApply:(...args)=>calls.push(args)}));
 await select(v,'位置选取来源范围','selected');assert.equal(button(v,'应用').disabled,true);assert.match(v.container.textContent,/来源图层没有选中/);assert.equal(v.workers.length,0);
 const points={kind:'vector',geojson:fc([{type:'Point',coordinates:[1,1]},{type:'Point',coordinates:[1,1]},{type:'Point',coordinates:[3,1]}])};
 await v.render(React.createElement(Panel,{...p,contents:{...p.contents,a:points},selection:[{layerId:'a',index:0,version:'v'}],onApply:(...args)=>calls.push(args)}));
 await select(v,'位置选取选择图层','a');const exclude=[...v.container.querySelectorAll('input[type=checkbox]')].find(input=>input.parentElement.textContent.includes('排除要素自身'));await v.click(exclude);
 await v.click(button(v,'应用'));assert.deepEqual(calls.at(-1),['a',[1]]);assert.deepEqual(v.workers.at(-1).payload.selectingIndices,[0]);
});
test('distance controls validate values and the Worker receives metres or kilometres explicitly',async t=>{
 const v=await setup(t),p=props();await v.render(React.createElement(Panel,p));await select(v,'空间关系','within_distance');
 await v.setInput(label(v,'搜索距离'),'-1');assert.equal(button(v,'应用').disabled,true);assert.match(v.container.textContent,/距离须为/);
 await v.setInput(label(v,'搜索距离'),'0');await select(v,'搜索距离单位','km');await v.click(button(v,'预览'));
 assert.equal(v.workers[0].payload.distance,0);assert.equal(v.workers[0].payload.unit,'km');assert.match(v.container.querySelector('.gs-query-result').textContent,/EPSG:32631/);
});
test('selection methods combine sets, while switch and clear ignore missing source selections',async t=>{
 const v=await setup(t);let state;const p=props();function Harness(){state=Hook({...p,onActive(){},onRefresh(){},onAgent(){}});return React.createElement(Panel,{...p,selection:state.selection,onApply:state.selectLayer});}
 await v.render(React.createElement(Harness));await act(()=>state.selectLayer('a',[2]));await select(v,'位置选取方式','add');await v.click(button(v,'应用'));await v.click(button(v,'应用'));assert.deepEqual(state.selection.map(h=>h.index),[2,0,1]);
 await select(v,'位置选取方式','subset');await v.click(button(v,'应用'));assert.deepEqual(state.selection.map(h=>h.index),[0,1]);
 await select(v,'位置选取方式','remove');await v.click(button(v,'应用'));assert.deepEqual(state.selection,[]);
 await select(v,'位置选取来源范围','selected');await select(v,'位置选取方式','switch');await v.click(button(v,'应用'));assert.deepEqual(state.selection.map(h=>h.index),[0,1,2,3]);
 await select(v,'位置选取方式','clear');await v.click(button(v,'应用'));assert.deepEqual(state.selection,[]);
});
test('cancelling or changing the relationship terminates pending work and discards late results',async t=>{
 const v=await setup(t,{defer:true}),calls=[],p=props();await v.render(React.createElement(Panel,{...p,onApply:(...args)=>calls.push(args)}));
 await v.click(button(v,'应用'));assert.match(v.container.textContent,/正在计算空间关系/);await v.click(button(v,'取消计算'));assert.equal(v.workers[0].terminated,true);await act(async()=>v.workers[0].finish());assert.deepEqual(calls,[]);
 await v.click(button(v,'应用'));await select(v,'空间关系','within_clementini');assert.equal(v.workers[1].terminated,true);await act(async()=>v.workers[1].finish());assert.deepEqual(calls,[]);
 await v.click(button(v,'确定'));await act(async()=>v.workers[2].finish());assert.deepEqual(calls,[['a',[0]]]);
});
test('resource changes, edit locking and unmounts fence outstanding requests',async t=>{
 const v=await setup(t,{defer:true}),calls=[],p=props();const render=extra=>v.render(React.createElement(Panel,{...p,onApply:(...args)=>calls.push(args),...extra}));await render({});await v.click(button(v,'应用'));
 await render({project:{...p.project,layers:p.project.layers.map(layer=>({...layer,resource:{...layer.resource,version:'v2'}}))}});await act(async()=>v.workers[0].finish());assert.deepEqual(calls,[]);assert.equal(v.workers[0].terminated,true);
 await v.click(button(v,'应用'));await render({editing:true});await act(async()=>v.workers[1].finish());assert.deepEqual(calls,[]);assert.equal(button(v,'应用').disabled,true);
 await render({});await v.click(button(v,'应用'));await v.render(null);await act(async()=>v.workers[2].finish());assert.deepEqual(calls,[]);assert.equal(v.workers[2].terminated,true);
});
test('source selection changes invalidate the preview before applying a new subset',async t=>{
 const v=await setup(t,{defer:true}),calls=[],p=props(),selected=[{layerId:'b',index:0,version:'v'}];
 await v.render(React.createElement(Panel,{...p,selection:selected,onApply:(...args)=>calls.push(args)}));await select(v,'位置选取来源范围','selected');await v.click(button(v,'应用'));
 await v.render(React.createElement(Panel,{...p,selection:[],onApply:(...args)=>calls.push(args)}));await act(async()=>v.workers[0].finish());assert.deepEqual(calls,[]);assert.equal(button(v,'应用').disabled,true);
});
test('invalid geometry preserves the selection and input switching targets the correct attribute table',async t=>{
 const v=await setup(t),p=props(),calls=[],tables=[];
 const bad={type:'Polygon',coordinates:[[[0,0],[2,2],[2,0],[0,2],[0,0]]]};
 await v.render(React.createElement(Panel,{...p,contents:{...p.contents,b:{kind:'vector',geojson:fc([bad])}},onApply:(...args)=>calls.push(args),onTable:id=>tables.push(id)}));await v.click(button(v,'应用'));assert.match(v.container.querySelector('[role=alert]').textContent,/拓扑无效/);assert.deepEqual(calls,[]);
 await select(v,'位置选取输入图层','b');await v.click(button(v,'属性表'));assert.deepEqual(tables,['b']);assert.equal(label(v,'位置选取输入图层').options.length,2);
});
test('map and table entries share panel state, and project switch closes both selection panels',async t=>{
 const v=await setup(t);let state;const p=props();function Harness({project}){state=Hook({...p,project,onActive(){},onRefresh(){},onAgent(){}});return React.createElement(React.Fragment,null,React.createElement(Commands,{state,project,onTable(){}}),React.createElement(FeaturePanel,{state,project,contents:p.contents,activeLayerId:'a',onTable(){}}),React.createElement(Table,{name:'a',kind:'vector',geojson:p.contents.a.geojson,onClose(){},onLocation:state.openLocation}));}
 await v.render(React.createElement(Harness,{project:p.project}));await act(()=>state.openQuery());await v.click([...v.container.querySelectorAll('[aria-label="地图要素操作"] button')].find(item=>item.textContent==='按位置选取'));assert.equal(state.locationOpen,true);assert.equal(state.queryOpen,false);
 await act(()=>state.setLocationOpen(false));await v.click([...v.container.querySelectorAll('[aria-label="属性表要素选择"] button')].find(button=>button.textContent==='按位置选取'));assert.equal(state.locationOpen,true);
 await act(()=>state.openQuery());assert.equal(state.locationOpen,false);await v.render(React.createElement(Harness,{project:{...p.project,id:'other'}}));assert.equal(state.queryOpen,false);assert.equal(state.locationOpen,false);
});
