import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {captureSelection,selectionInputField} from '../src/workbench/selectionActions.mjs';
import {prepareBrowserJob} from '../src/processing/job.mjs';
import {compileComponent,domHarness,React,act,deferred} from './helpers/react-dom.mjs';
const Panel=await compileComponent(new URL('../src/workbench/SelectionActionsPanel.tsx',import.meta.url),'SelectionActionsPanel');
const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
const Hook=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'useFeatureWorkspace');
const {tools}=JSON.parse(readFileSync(new URL('fixtures/registered-tools.json',import.meta.url)));
const tool=tools.find(t=>t.id==='vector.centroid');
const button=(v,name)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===name);
const reply=data=>({ok:true,json:async()=>({data})});
function props(mode='export'){
 const resource={kind:'dataset',id:'original',version:'v'},project={id:'p',layers:[{id:'a',name:'原图层',visible:true,resource}]},geojson={type:'FeatureCollection',features:[0,1,2].map(i=>({type:'Feature',id:'same',geometry:{type:'Point',coordinates:[115+i*.001,26]},properties:{value:i}}))},contents={a:{kind:'vector',descriptor:{feature_count:3,geometry_types:['Point'],fields:[]},geojson}};
 const selection=[{layerId:'a',index:2,version:'v'},{layerId:'a',index:0,version:'v'}];
 return {project,contents,tools:[tool],action:{mode,groups:captureSelection(project,contents,selection,'a')},editing:false,onClose(){},onAccepted(){}};
}
test('captured groups keep original indices, resource version and active-layer order; stale hits are excluded',()=>{
 const p=props();p.project.layers.push({...p.project.layers[0],id:'b'});p.contents.b=p.contents.a;
 const groups=captureSelection(p.project,p.contents,[{layerId:'a',index:2,version:'v'},{layerId:'a',index:0,version:'v'},{layerId:'b',index:1,version:'v'},{layerId:'a',index:1,version:'old'}],'b');
 assert.deepEqual(groups.map(g=>[g.layerId,g.indices]),[['b',[1]],['a',[0,2]]]);assert.notEqual(groups[1].resource,p.project.layers[0].resource);
 assert.equal(selectionInputField(tool,['Point']),'source');assert.equal(selectionInputField(tools.find(t=>t.id==='vector.boundary'),['Point']),null);assert.equal(selectionInputField(tools.find(t=>t.id==='raster.kernel_density'),['Point']),null);
 assert.equal(selectionInputField(tools.find(t=>t.id==='vector.dissolve'),['Point']),null);assert.equal(selectionInputField(tools.find(t=>t.id==='vector.difference'),['Point']),null);
});
test('reopening a selection action captures a fresh selection and remount identity',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const p=props();let state;
 function Harness(){state=Hook({...p,activeLayerId:'a',onActive(){},onRefresh(){},onAgent(){}});return null;}
 await v.render(React.createElement(Harness));await act(()=>state.selectLayer('a',[0]));await act(()=>state.openSelectionAction('export'));const first=state.selectionAction;
 await act(()=>state.selectLayer('a',[2]));assert.deepEqual(first.groups[0].indices,[0]);await act(()=>state.openSelectionAction('analyze'));assert.notEqual(state.selectionAction.id,first.id);assert.deepEqual(state.selectionAction.groups[0].indices,[2]);
});
test('export submits fixed server-side positions and exposes a new-layer download after saving',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const p=props(),calls=[],accepted=[];globalThis.fetch=async(url,options)=>{calls.push(JSON.parse(options.body));return reply({layer_id:'snapshot',resource:{kind:'dataset',id:'snap',version:'sv'},selected_count:2});};
 await v.render(React.createElement(Panel,{...p,onAccepted:(...args)=>accepted.push(args)}));await v.click(button(v,'导出为新图层'));
 assert.deepEqual(calls[0].body.indices,[0,2]);assert.equal(calls[0].body.visible,true);assert.equal(calls[0].body.expected_resource.id,'original');assert.equal(accepted[0][1],true);assert.ok(button(v,'下载 GeoJSON'));assert.match(v.container.textContent,/2 个要素/);
});
test('retry after ambiguous failure reuses the idempotency key',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const requests=[];globalThis.fetch=async(url,options)=>{requests.push(JSON.parse(options.body));if(requests.length===1)throw new Error('network');return reply({layer_id:'s',selected_count:2});};
 await v.render(React.createElement(Panel,props()));await v.click(button(v,'导出为新图层'));await v.click(button(v,'导出为新图层'));assert.equal(requests[0].body.request_key,requests[1].body.request_key);
});
test('stale source and editing lock prevent saving; unmount ignores a late response',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const p=props(),calls=[];
 await v.render(React.createElement(Panel,{...p,project:{...p.project,layers:[{...p.project.layers[0],resource:{...p.project.layers[0].resource,version:'new'}}]}}));assert.equal(button(v,'导出为新图层').disabled,true);
 await v.render(React.createElement(Panel,{...p,editing:true}));assert.equal(button(v,'导出为新图层').disabled,true);
 const pending=deferred();globalThis.fetch=()=>pending.promise;await v.render(React.createElement(Panel,{...p,onAccepted:value=>calls.push(value)}));await v.click(button(v,'导出为新图层'));await v.render(null);await act(async()=>pending.resolve(reply({layer_id:'s',selected_count:2})));assert.deepEqual(calls,[]);
});
test('selected-only analysis prepares hidden input, locks it in the tool and submits that resource',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const p=props('analyze'),calls=[],snapshot={layer_id:'s',resource:{kind:'dataset',id:'snapshot',version:'sv'},selected_count:2};
 globalThis.fetch=async(url,options)=>{const request=JSON.parse(options.body);calls.push(request);return reply(request.path==='/v1/implementations'?{implementations:[{tool_id:tool.id,id:'python',available:true}]}:request.path.endsWith('/selection')?snapshot:{});};
 function Harness(){const [state,setState]=React.useState(p);return React.createElement(Panel,{...state,onAccepted:()=>setState(old=>({...old,project:{...old.project,layers:[...p.project.layers,{id:'s',name:'选中快照',resource:snapshot.resource,visible:false}]},contents:{...old.contents,s:{...p.contents.a,descriptor:{...p.contents.a.descriptor,feature_count:2},geojson:{...p.contents.a.geojson,features:[p.contents.a.geojson.features[0],p.contents.a.geojson.features[2]]}}}}))});}
 await v.render(React.createElement(Harness));await v.click(button(v,'准备选中要素分析'));assert.equal(calls[0].body.visible,false);
 const input=v.container.querySelector('[aria-label="选中要素输入快照"]');assert.equal(input.disabled,true);assert.equal(input.value,'snapshot');assert.match(v.container.textContent,/固定快照 2/);
 const engine=v.container.querySelector('[aria-label="执行引擎"]');engine.value='python';await v.event(engine,new v.window.Event('change',{bubbles:true}));await v.click(button(v,'运行分析'));
 assert.equal(calls.at(-1).body.input.source.id,'snapshot');assert.notEqual(calls.at(-1).body.input.source.id,'original');
});
test('removed fixed input blocks analysis rather than falling back to another full layer',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const p=props();globalThis.fetch=async()=>reply({implementations:[]});
 await v.render(React.createElement(Dialog,{tool,project:p.project,contents:p.contents,offset:0,fixedSelection:{field:'source',layerId:'gone',resource:{kind:'dataset',id:'snapshot',version:'sv'},count:2},onClose(){},onAccepted(){}}));assert.match(v.container.textContent,/快照已移除/);
});
test('browser engine loads only the immutable subset for the same selected-only tool',()=>{
 const p=props(),resource={kind:'dataset',id:'snapshot',version:'sv'},features=[p.contents.a.geojson.features[0],p.contents.a.geojson.features[2]];
 p.project.layers.push({id:'s',name:'snapshot',resource,visible:false});p.contents.s={...p.contents.a,descriptor:{feature_count:2},geojson:{type:'FeatureCollection',features}};
 const job=prepareBrowserJob(tool,{source:{kind:'dataset',id:'snapshot'}},p.project,p.contents,'subset','key');assert.deepEqual(job.computation.collections.source.features,features);assert.equal(job.publication.sources.source.resource.id,'snapshot');assert.equal(job.computation.collections.source.features.length,2);
});

test('generic buffer distinguishes the six-feature layer from two current hits',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());
 const {project,contents}=props();
 contents.a.geojson.features.push(...contents.a.geojson.features);
 contents.a.descriptor.feature_count=6;
 const selection=[0,1,1,2].map((index,i)=>({layerId:'a',version:i===3?'old':'v',index}));
 const calls=[];
 globalThis.fetch=async()=>reply({implementations:[]});
 await v.render(React.createElement(Dialog,{tool:tools.find(t=>t.id==='vector.buffer'),project,contents,selection,
   offset:0,onClose(){},onAccepted(){},onUseSelection:(...args)=>calls.push(args)}));
 assert.match(v.container.textContent,/全层 6 个要素运行，已选 2 个/);
 await v.click(button(v,'仅分析选中要素'));
 assert.deepEqual(calls,[['a','vector.buffer']]);
});
