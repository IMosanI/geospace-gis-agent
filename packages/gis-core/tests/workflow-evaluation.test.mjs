import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {graphIssues,importGraph} from '../src/workbench/modelBuilder/graph.mjs';
import {inputPorts} from '../src/workbench/modelBuilder/referencePorts.mjs';
import {mergeSelection,queryFeatureIndices,selectionMessage} from '../src/workbench/featureSelection.mjs';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';
const {tools}=JSON.parse(readFileSync(new URL('fixtures/registered-tools.json',import.meta.url)));
const Inspector=await compileComponent(new URL('../src/workbench/modelBuilder/ModelInspector.tsx',import.meta.url),'ModelInspector');
const FeatureHook=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'useFeatureWorkspace');
const FeaturePanel=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'FeatureWorkspace');
const Table=await compileComponent(new URL('../src/workbench/AttributeTable.tsx',import.meta.url),'AttributeTable');
const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
const button=(v,text)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);
const reply=data=>({ok:true,json:async()=>({data})});

test('list port checker distinguishes connected metadata from conflicting fixed resources',()=>{
 const tool={...tools.find(t=>t.id==='raster.calculator'),output_type:'raster',ports:[],reference_lists:['rasters'],reference_list_types:{rasters:'raster'}};
 const source={id:'s',kind:'input',layer_id:'layer'},calc={id:'c',kind:'tool',tool_id:tool.id,parameters:{rasters:[{alias:'P',band:1}],expression:'P'}},out={id:'o',kind:'output'};
 const graph={nodes:[source,calc,out],edges:[{source:'s',target:'c',target_port:'rasters:0'},{source:'c',target:'o',target_port:'source'}]};
 assert.equal(inputPorts(tool,calc)[0].kind,'raster');assert.deepEqual(graphIssues(graph,[tool],{layer:'raster'}),[]);
 calc.parameters.rasters[0].id='fixed';assert.ok(graphIssues(graph,[tool],{layer:'raster'}).some(i=>i.message.includes('固定参数')));
});
test('selection handles toggling duplicate feature IDs and typed queries',()=>{
 const a={layerId:'a',index:0},b={layerId:'a',index:1};assert.deepEqual(mergeSelection([a],[b],true),[a,b]);assert.deepEqual(mergeSelection([a,b],[a],true),[b]);
 const collection={features:[{id:'same',properties:{n:12}},{id:'same',properties:{n:'12'}},{properties:{n:null}}]};
 assert.deepEqual(queryFeatureIndices(collection,'n','eq','12'),[0]);assert.deepEqual(queryFeatureIndices(collection,'n','eq','"12"'),[1]);assert.deepEqual(queryFeatureIndices(collection,'n','gt','10'),[0]);assert.deepEqual(queryFeatureIndices(collection,'n','is_null',''),[2]);
 assert.match(selectionMessage({id:'p',layers:[{id:'a',resource:{version:'v'}}]},{a:{geojson:collection}},[b]),/feature_index/);
});
test('inspector selects upstream raster list input and retains alias metadata',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const events=[];
 const tool={...tools.find(t=>t.id==='raster.weighted_mean'),ports:[],reference_lists:['rasters'],reference_list_types:{rasters:'raster'}},node={id:'w',kind:'tool',tool_id:tool.id,parameters:{rasters:[{alias:'P',weight:2}]}};
 await v.render(React.createElement(Inspector,{node,graph:{nodes:[node,{id:'up',kind:'tool',tool_id:'raster.normalize',label:'标准化'}],edges:[]},catalog:[tool,{id:'raster.normalize',output_type:'raster'}],project:{layers:[]},contents:{},issues:[],onChange(){},onConnect:(...args)=>events.push(args),onDisconnect(){},onDelete(){},onKeep(){}}));
 const select=v.container.querySelector('[aria-label="模型列表来源 1"]');select.value='node:up';await v.event(select,new v.window.Event('change',{bubbles:true}));assert.deepEqual(events,[['up','w','rasters:0']]);assert.equal(node.parameters.rasters[0].alias,'P');
});

const feature={type:'Feature',id:'same',geometry:{type:'Point',coordinates:[114,26]},properties:{value:1}};
function setupFeature(){return {project:{id:'project',view:{mode:'2d'},layers:[{id:'layer',visible:true,name:'来源',resource:{kind:'dataset',id:'source',version:'v'}}]},contents:{layer:{kind:'vector',geojson:{type:'FeatureCollection',features:[structuredClone(feature)]}}}};}
test('selection edit stages typed properties, undo and sends correct version-checked API request',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[],agents=[];let state;
 globalThis.fetch=async(url,options)=>{calls.push(JSON.parse(options.body));return reply({});};
 const props=setupFeature();function Harness(){state=FeatureHook({...props,activeLayerId:'layer',onActive(){},onRefresh(){},onAgent:value=>agents.push(value)});return React.createElement(FeaturePanel,{state, ...props,activeLayerId:'layer',onTable(){}});}
 await v.render(React.createElement(Harness));await act(()=>state.select([{layerId:'layer',index:0}]));await act(()=>state.beginEdit());
 await act(()=>state.patch({'layer:0':{...feature,properties:{value:42}}}));await act(()=>state.undo());assert.deepEqual(state.changes,{});
 await act(()=>state.geometry([{layerId:'layer',index:0,geometry:{type:'Point',coordinates:[115,27]}}]));await act(()=>state.save());
 assert.equal(calls.length,1);assert.equal(calls[0].path,'/v1/projects/project/layers/layer/features');assert.equal(calls[0].body.expected_resource.version,'v');assert.deepEqual(calls[0].body.changes[0].feature.geometry.coordinates,[115,27]);
 await act(()=>state.send());assert.deepEqual(agents[0].references,[{project_id:'project',type:'selection',id:'layer',version:'v',name:'来源',indices:[0]}]);assert.equal(calls.length,1);
});
test('map context menu exposes selection actions and project switch clears state',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let state;const props=setupFeature();function Harness({project}){state=FeatureHook({...props,project,activeLayerId:'layer',onActive(){},onRefresh(){},onAgent(){}});return React.createElement(FeaturePanel,{state,...props,project,activeLayerId:'layer',onTable(){}});}
 await v.render(React.createElement(Harness,{project:props.project}));await act(()=>state.openContext({x:100,y:100,hits:[{layerId:'layer',index:0}]}));assert.equal(v.container.querySelectorAll('[role="menuitem"]').length,10);
 await v.click(button(v,'查看要素属性'));assert.match(v.container.textContent,/原始序号 1/);
 await v.render(React.createElement(Harness,{project:{...props.project,id:'other'}}));assert.deepEqual(state.selection,[]);assert.equal(state.context,null);
});
test('attribute table selection is driven by original indices after sorting',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const saved=globalThis.ResizeObserver;globalThis.ResizeObserver=class{observe(){}disconnect(){}};t.after(()=>globalThis.ResizeObserver=saved);const calls=[];
 await v.render(React.createElement(Table,{name:'table',geojson:{type:'FeatureCollection',features:[feature,{...feature,properties:{value:0}}]},kind:'vector',onClose(){},selectedIndices:[0],onSelect:(...args)=>calls.push(args)}));
 await v.click(v.container.querySelector('[aria-label="选择要素 2"]'));assert.deepEqual(calls,[[1,true]]);assert.equal(v.container.querySelector('tr[aria-selected="true"] input').getAttribute('aria-label'),'选择要素 1');
});
test('normalization tool UI submits explicit direction and constant policy',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let request;globalThis.fetch=async(url,options)=>{request=JSON.parse(options.body);return reply({});};
 const project={id:'p',layers:[{id:'r',name:'栅格',resource:{kind:'raster',id:'raster'}}]},contents={r:{kind:'raster',descriptor:{count:1}}};
 await v.render(React.createElement(Dialog,{tool:tools.find(t=>t.id==='raster.normalize'),project,contents,onClose(){},onAccepted(){},offset:0}));await v.click(button(v,'运行'));
 assert.deepEqual(request.body.input,{source:{kind:'raster',id:'raster'},band:1,direction:'positive',constant_policy:'zero'});
});
