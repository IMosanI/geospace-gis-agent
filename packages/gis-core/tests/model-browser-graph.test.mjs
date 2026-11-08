import test from 'node:test';
import assert from 'node:assert/strict';
import {browserContracts} from '../src/processing/contract.mjs';
import {emptyGraph,addNode,importGraph,graphIssues,modelBrowserEngine} from '../src/workbench/modelBuilder/graph.mjs';
import {pythonModelScript} from '../src/workbench/modelBuilder/pythonExport.mjs';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
const Inspector=await compileComponent(new URL('../src/workbench/modelBuilder/ModelInspector.tsx',import.meta.url),'ModelInspector');
const toolFor=(id,version='1.0.0')=>({id,version,name:id,description:'合成测试',ports:[],output_type:id.startsWith('insar')||id==='raster.index'?'raster':'vector',input_schema:{properties:{}}});
function graphFor(tool){return addNode(emptyGraph(),'tool',tool);}
test('all contracted tool selections survive portable JSON with defaults and reject wrong engines',()=>{
 let count=0;
 for(const contract of browserContracts)for(const [id,version] of Object.entries(contract.tools)){
  count++;const tool=toolFor(id,version),graph=graphFor(tool);
  assert.equal(modelBrowserEngine(tool).id,contract.id);
  assert.equal(graph.nodes[0].implementation_id,undefined);
  graph.nodes[0].implementation_id=contract.id;
  assert.deepEqual(importGraph(JSON.stringify(graph)),graph);
  assert.equal(graphIssues(graph,[tool]).some(i=>i.node_id===graph.nodes[0].id&&i.message.includes('执行位置')),false);
  assert.ok(graphIssues(graph,[{...tool,version:'future'}]).some(i=>i.message.includes('执行位置')));
  graph.nodes[0].implementation_id='browser-unknown';
  assert.throws(()=>importGraph(JSON.stringify(graph)),/执行位置/);
 }
 assert.equal(count,13);
 assert.equal(modelBrowserEngine(undefined),undefined);
 assert.equal(modelBrowserEngine(toolFor('unregistered')),undefined);
 assert.equal(modelBrowserEngine({id:'vector.centroid'}),undefined);
});
test('legacy/default GIS choice remains compatible and browser implementations cannot cross tool contracts',()=>{
 const graph=graphFor(toolFor('terrain.slope'));
 for(const value of [undefined,null,'','python']){
  graph.nodes[0].implementation_id=value;
  const loaded=importGraph(JSON.stringify(graph));
  assert.equal(loaded.nodes[0].implementation_id,value==='python'?'python':undefined);
 }
 for(const value of ['browser-raster','browser-jsts','browser-geolibre',false,12,{},[]]){
  graph.nodes[0].implementation_id=value;assert.throws(()=>importGraph(JSON.stringify(graph)),/执行位置/);
 }
 const input=addNode(emptyGraph(),'input');input.nodes[0].implementation_id='browser-raster';
 assert.throws(()=>importGraph(JSON.stringify(input)),/节点/);
});
test('Inspector exposes only matching tool-version execution location and changing it preserves parameters',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());
 const tool=toolFor('raster.index'),graph=graphFor(tool);graph.nodes[0].parameters={band_a:2,band_b:1};
 let changed;
 const props={graph,node:graph.nodes[0],catalog:[tool],project:{layers:[]},contents:{},issues:[],onChange:n=>{changed=n;},onConnect(){},onDisconnect(){},onDelete(){},onKeep(){}};
 await v.render(React.createElement(Inspector,props));
 const select=v.container.querySelector('[aria-label="执行位置"]');
 assert.deepEqual([...select.options].map(o=>o.value),['','browser-raster']);
 select.value='browser-raster';await v.event(select,new v.window.Event('change',{bubbles:true}));
 assert.equal(changed.implementation_id,'browser-raster');assert.deepEqual(changed.parameters,{band_a:2,band_b:1});
 await v.render(React.createElement(Inspector,{...props,node:changed}));
 assert.ok(v.container.textContent.includes('工作台确认'));
 const rerendered=v.container.querySelector('[aria-label="执行位置"]');rerendered.value='';
 await v.event(rerendered,new v.window.Event('change',{bubbles:true}));
 assert.equal(Object.hasOwn(changed,'implementation_id'),false);
 await v.render(React.createElement(Inspector,{...props,catalog:[{...tool,version:'future'}]}));
 assert.deepEqual([...v.container.querySelector('[aria-label="执行位置"]').options].map(o=>o.value),['']);
});
test('Python export preserves browser selection and explicitly requires workbench confirmation',()=>{
 const graph=graphFor(toolFor('raster.index'));graph.nodes[0].implementation_id='browser-raster';
 const script=pythonModelScript(graph,'synthetic-project');
 assert.ok(script.includes('工作台'));assert.ok(script.includes('确认'));assert.ok(script.includes('not a standalone offline Python computation'));
 assert.ok(script.includes('browser-raster'));assert.ok(script.includes('/model-runs'));
 delete graph.nodes[0].implementation_id;
 assert.equal(pythonModelScript(graph,'synthetic-project').includes('not a standalone offline Python computation'),false);
});

test('QGIS buffer can be selected, checked, exported and reimported without changing inputs',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());
 const tool=toolFor('vector.buffer'),graph=graphFor(tool);graph.nodes[0].parameters={distance:100,unit:'m'};
 let changed;
 await v.render(React.createElement(Inspector,{graph,node:graph.nodes[0],catalog:[tool],project:{layers:[]},contents:{},issues:[],onChange:n=>{changed=n;},onConnect(){},onDisconnect(){},onDelete(){},onKeep(){}}));
 const select=v.container.querySelector('[aria-label="执行位置"]');
 assert.ok([...select.options].some(option=>option.value==='qgis'));
 select.value='qgis';await v.event(select,new v.window.Event('change',{bubbles:true}));
 assert.deepEqual(changed.parameters,{distance:100,unit:'m'});
 graph.nodes[0]=changed;
 assert.deepEqual(importGraph(JSON.stringify(graph)),graph);
 assert.equal(graphIssues(graph,[tool]).some(issue=>issue.message.includes('执行位置')),false);
 assert.ok(pythonModelScript(graph,'test-project').includes('qgis'));
 graph.nodes[0].tool_id='vector.query';
 assert.throws(()=>importGraph(JSON.stringify(graph)),/执行位置/);
});
