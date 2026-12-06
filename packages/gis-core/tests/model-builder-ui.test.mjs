import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act,deferred} from './helpers/react-dom.mjs';
const ModelBuilder=await compileComponent(new URL('../src/workbench/modelBuilder/ModelBuilder.tsx',import.meta.url),'ModelBuilder');
const project={id:'p',layers:[{id:'layer',name:'Points',resource:{kind:'dataset',id:'d',version:'v'}}]};
const contents={layer:{kind:'vector',descriptor:{}}};
const tool={id:'vector.buffer',name:'Buffer',description:'Buffer',output_type:'vector',ports:[{name:'source',kind:'vector',required:false}],input_schema:{properties:{source:{type:'object'},distance:{type:'number',exclusiveMinimum:0},unit:{type:'string',enum:['m','km'],default:'m'}},required:['distance']}};
function setup(v,t,{graph,saved,saveResult,validation,models=[],desktopImport,desktopExport}={}){
 const old=Object.getOwnPropertyDescriptor(globalThis,'sessionStorage');Object.defineProperty(globalThis,'sessionStorage',{configurable:true,value:v.window.sessionStorage});t.after(()=>{if(old)Object.defineProperty(globalThis,'sessionStorage',old);else delete globalThis.sessionStorage;});
 v.window.confirm=()=>{throw new Error('Native confirm must not be used');};const calls=[];
 if(graph)sessionStorage.setItem('geospace-model-draft-p',JSON.stringify({graph,saved}));
 globalThis.fetch=async(_url,options)=>{const c=JSON.parse(options.body);calls.push(c);let data;
  if(c.path==='/v1/model-tools')data={tools:[tool]};else if(c.method==='POST'&&c.path.endsWith('/models/validate'))data=validation||{valid:true,issues:[]};else if(c.method==='POST'&&c.path.endsWith('/models/import-desktop'))data=desktopImport||{format:'qgis_model3',graph:draft(),summary:{mapped_tools:1,unmapped_tools:0},warnings:[]};else if(c.method==='POST'&&c.path.endsWith('/models/export-desktop'))data=desktopExport?desktopExport(c.body):{format:c.body.format,filename:'out.model3',media_type:'application/xml',content_text:'<Option/>',warnings:[]};else if(['POST','PATCH'].includes(c.method)&&/\/models(?:\/m)?$/.test(c.path)){data=saveResult?await saveResult.promise:{id:'m',revision:1,graph:c.body.graph};}else if(c.method==='POST'&&c.path.endsWith('/model-runs'))data={id:'r',status:'queued',graph:saved?.graph||graph,steps:[],outputs:[]};else if(c.path.endsWith('/models'))data={models};else if(c.path.endsWith('/model-runs'))data={runs:[]};else throw new Error('Unexpected '+c.path);
  return {ok:true,json:async()=>({status:200,data})};
 };return calls;
}
function draft(){return {version:1,name:'Saved draft',nodes:[{id:'in',kind:'input',label:'Points',layer_id:'layer',position:{x:80,y:80}},{id:'buffer',kind:'tool',label:'Buffer',tool_id:'vector.buffer',parameters:{distance:100,unit:'m'},position:{x:360,y:80}},{id:'out',kind:'output',label:'Buffer result',position:{x:640,y:80}}],edges:[{id:'e1',source:'in',target:'buffer',target_port:'source'},{id:'e2',source:'buffer',target:'out',target_port:'source'}]};}
const button=(v,text)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);
test('restores unsaved model graph and preserves later edits while a save is pending',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft(),pending=deferred();const calls=setup(v,t,{graph,saveResult:pending});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));
 assert.equal(v.container.querySelectorAll('.gs-model-node').length,3);
 await v.click(button(v,'保存'));await v.setInput(v.container.querySelector('[aria-label="模型名称"]'),'Edited while saving');
 await act(async()=>pending.resolve({id:'m',revision:1,graph}));
 assert.equal(v.container.querySelector('[aria-label="模型名称"]').value,'Edited while saving');assert.ok(button(v,'▶ 运行').disabled);
 const persisted=JSON.parse(sessionStorage.getItem('geospace-model-draft-p'));assert.equal(persisted.graph.name,'Edited while saving');assert.equal(persisted.saved.revision,1);
 assert.equal(calls.filter(c=>c.method==='POST'&&c.path.endsWith('/models')).length,1);
});
test('keyboard/click ports connect, edges delete, node movement and arrange update the graph',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft();graph.edges=[];setup(v,t,{graph});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));
 await v.click(v.container.querySelector('[aria-label="选择 Points 的输出端口"]'));assert.ok(v.container.querySelector('.gs-model-node.input').classList.contains('armed'));
 await v.click(v.container.querySelector('[aria-label="连接到 Buffer source"]'));assert.equal(v.container.querySelectorAll('.gs-model-wire').length,1);
 const move=v.container.querySelector('[aria-label="移动节点 Buffer"]');await v.event(move,new v.window.KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
 assert.equal(JSON.parse(sessionStorage.getItem('geospace-model-draft-p')).graph.nodes[1].position.x,370);
 await v.event(v.container.querySelector('.gs-model-wire-hit'),new v.window.MouseEvent('click',{bubbles:true}));
 assert.equal(v.container.querySelectorAll('.gs-model-wire.selected').length,1);
 await v.click(button(v,'删除选中连接'));assert.equal(v.container.querySelectorAll('.gs-model-wire').length,0);
 await v.event(move,new v.window.KeyboardEvent('keydown',{key:'z',ctrlKey:true,bubbles:true}));assert.equal(v.container.querySelectorAll('.gs-model-wire').length,1);
 await v.event(move,new v.window.KeyboardEvent('keydown',{key:'y',ctrlKey:true,bubbles:true}));assert.equal(v.container.querySelectorAll('.gs-model-wire').length,0);
 const scrollStage=v.container.querySelector('.gs-model-scroll');
 await v.event(scrollStage,new v.window.WheelEvent('wheel',{deltaY:-50,bubbles:true,cancelable:true}));assert.equal(v.container.querySelector('[aria-label="当前画布缩放"]').textContent,'108%');
 await v.click(v.container.querySelector('[aria-label="回正画布"]'));assert.equal(v.container.querySelector('[aria-label="当前画布缩放"]').textContent,'100%');
 await v.click(button(v,'自动排列'));assert.equal(v.container.querySelectorAll('.gs-model-node').length,3);
});
test('cyclic imported graph arrange displays an error without crashing',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft();graph.edges.push({id:'cycle',source:'buffer',target:'buffer',target_port:'source'});setup(v,t,{graph});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));await v.click(button(v,'自动排列'));
 assert.ok(v.container.querySelector('[role="alert"]').textContent.includes('循环'));assert.equal(v.container.querySelectorAll('.gs-model-node').length,3);
});
test('run submits saved revision and does not run a modified graph',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft(),saved={id:'m',revision:3,graph};const calls=setup(v,t,{graph,saved});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));assert.equal(button(v,'▶ 运行').disabled,false);
 await v.click(button(v,'▶ 运行'));const call=calls.find(c=>c.method==='POST'&&c.path.endsWith('/model-runs'));assert.equal(call.body.model_id,'m');assert.equal(call.body.revision,3);assert.ok(call.body.request_key);
 await v.setInput(v.container.querySelector('[aria-label="模型名称"]'),'New edit');assert.equal(button(v,'▶ 运行').disabled,true);
});
test('starting a new model while saving does not reuse the old saved identity',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft(),pending=deferred();setup(v,t,{graph,saveResult:pending});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));await v.click(button(v,'保存'));
 // New is disabled during a save through the toolbar, while other source
 // changes may arrive from a file operation started before the request.
 assert.ok(button(v,'新建').disabled);
 await v.setInput(v.container.querySelector('[aria-label="模型名称"]'),'Still same draft');
 await act(async()=>pending.resolve({id:'m',revision:1,graph}));
 await v.click(button(v,'新建'));await v.click(button(v,'继续'));
 const state=JSON.parse(sessionStorage.getItem('geospace-model-draft-p'));assert.equal(state.saved,null);assert.equal(state.graph.nodes.length,0);
});
test('run checks actual tool parameters and locates invalid nodes without submitting work',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft();delete graph.nodes[1].parameters.distance;
 const saved={id:'m',revision:1,graph};const calls=setup(v,t,{graph,saved,validation:{valid:false,issues:[{node_id:'buffer',message:'参数 distance：请填写缓冲距离'}]}});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));await v.click(button(v,'▶ 运行'));
 assert.equal(calls.filter(c=>c.method==='POST'&&c.path.endsWith('/model-runs')).length,0);
 assert.ok(v.container.querySelector('.gs-model-node.tool.selected'));
 assert.ok(v.container.textContent.includes('请填写缓冲距离'));
});

async function chooseSaved(v,id){await v.event(v.container.querySelector('[aria-label="载入保存的模型"]'),new v.window.Event('focus'));await act(async()=>{const select=v.container.querySelector('[aria-label="载入保存的模型"]');select.value=id;select.dispatchEvent(new v.window.Event('change',{bubbles:true}));});}
test('AI saved model loads into an empty canvas without a native confirmation',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft();setup(v,t,{models:[{id:'m',revision:1,graph}]});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));await chooseSaved(v,'m');
 assert.equal(v.container.querySelectorAll('.gs-model-node').length,3);assert.equal(v.container.querySelector('dialog'),null);assert.equal(button(v,'▶ 运行').disabled,false);
});
test('replacing edited canvas uses a cancellable in-page dialog and preserves draft on cancel',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft(),incoming={...draft(),name:'Incoming'};setup(v,t,{graph,models:[{id:'m',revision:1,graph:incoming}]});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));await chooseSaved(v,'m');
 assert.equal(v.container.querySelector('dialog').open,true);await v.click(v.container.querySelector('dialog button[type="button"]'));assert.equal(v.container.querySelector('[aria-label="模型名称"]').value,'Saved draft');
 await chooseSaved(v,'m');await v.click(button(v,'继续'));assert.equal(v.container.querySelector('[aria-label="模型名称"]').value,'Incoming');assert.equal(v.container.querySelector('dialog'),null);
});
test('delete confirmation cancellation sends no delete request',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft(),saved={id:'m',revision:1,graph};const calls=setup(v,t,{graph,saved});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));await v.click(button(v,'删除保存副本'));assert.equal(v.container.querySelector('dialog').open,true);
 await v.event(v.container.querySelector('dialog'),new v.window.Event('cancel',{bubbles:true,cancelable:true}));assert.equal(v.container.querySelector('dialog'),null);assert.equal(calls.filter(c=>c.method==='DELETE').length,0);
});

test('unpositioned AI graphs auto arrange and reopen without a false dirty state',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft();
 for(const node of graph.nodes){delete node.position;if(node.kind==='tool'){node.implementation_id=null;node.label='';}if(node.kind==='input')node.label='';}
 const saved={id:'m',revision:1,graph};setup(v,t,{graph,saved,models:[saved]});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));
 const normalized=JSON.parse(sessionStorage.getItem('geospace-model-draft-p')).graph;
 assert.equal(new Set(normalized.nodes.map(n=>n.position.x+','+n.position.y)).size,3);
 assert.ok(v.container.querySelector('[aria-label="移动节点 Points"]'));assert.ok(v.container.querySelector('[aria-label="移动节点 Buffer"]'));
 assert.equal(button(v,'▶ 运行').disabled,false);
 await chooseSaved(v,'m');assert.equal(v.container.querySelector('dialog'),null);
 assert.equal(button(v,'▶ 运行').disabled,false);
 await v.setInput(v.container.querySelector('[aria-label="模型名称"]'),'');assert.equal(button(v,'保存').disabled,true);assert.equal(button(v,'▶ 运行').disabled,true);
 await v.setInput(v.container.querySelector('[aria-label="模型名称"]'),'Actual edit');assert.equal(button(v,'▶ 运行').disabled,true);
 assert.ok(graph.nodes.every(node=>node.position===undefined),'loading must not mutate the saved server graph');
});

test('ComfyUI inline widgets edit layer, tool params and output name directly on canvas nodes',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft();setup(v,t,{graph});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));
 assert.equal(v.container.querySelector('.gs-model-inspector').style.display,'none');
 const distInput=v.container.querySelector('[aria-label="Buffer 缓冲距离"]');
 assert.equal(distInput.value,'100');
 await v.setInput(distInput,'350');
 const outInput=v.container.querySelector('[aria-label="成果名称 Buffer result"]');
 await v.setInput(outInput,'缓冲区成果A');
 const persisted=JSON.parse(sessionStorage.getItem('geospace-model-draft-p')).graph;
 assert.equal(persisted.nodes[1].parameters.distance,350);
 assert.equal(persisted.nodes[2].label,'缓冲区成果A');
 await v.click(button(v,'属性面板'));
 assert.equal(v.container.querySelector('.gs-model-inspector').style.display,'');
});

test('extracting a scalar parameter creates a connected ParamNode and live-syncs value on tool card',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft();setup(v,t,{graph});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));
 await v.click(v.container.querySelector('[aria-label="提取共享参数 Buffer distance"]'));
 assert.equal(v.container.querySelectorAll('.gs-model-node.param').length,1);
 assert.equal(v.container.querySelectorAll('.gs-model-wire').length,3);
 const paramVal=v.container.querySelector('[aria-label="共享参数值 缓冲距离"]');
 assert.equal(paramVal.value,'100');
 await v.setInput(paramVal,'420');
 assert.ok(v.container.querySelector('.gs-model-node.tool').textContent.includes('420'));
 const persisted=JSON.parse(sessionStorage.getItem('geospace-model-draft-p')).graph;
 const paramNode=persisted.nodes.find(n=>n.kind==='param');
 assert.equal(paramNode.value,420);
 assert.equal(persisted.nodes.find(n=>n.id==='buffer').parameters.distance,undefined);
});

test('one-click save-and-run saves dirty draft with server key reordering, validates and submits model run',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft();
 const serverReordered={
  id:'m',revision:1,
  graph:{
   version:1,name:graph.name,
   nodes:graph.nodes.map(n=>({id:n.id,label:n.label,position:{x:n.position.x,y:n.position.y},collapsed:false,kind:n.kind,...(n.layer_id?{layer_id:n.layer_id}:{}),...(n.tool_id?{tool_id:n.tool_id,parameters:n.parameters,implementation_id:null}:{})})),
   edges:graph.edges,groups:[],notes:[],
  },
 };
 const calls=setup(v,t,{graph,saveResult:{promise:Promise.resolve(serverReordered)}});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));
 assert.equal(button(v,'▶ 运行').disabled,true);
 assert.equal(button(v,'▶ 保存并运行').disabled,false);
 await v.click(button(v,'▶ 保存并运行'));
 assert.equal(calls.filter(c=>c.method==='POST'&&c.path.endsWith('/models')).length,1);
 assert.equal(calls.filter(c=>c.method==='POST'&&c.path.endsWith('/models/validate')).length,1);
 assert.equal(calls.filter(c=>c.method==='POST'&&c.path.endsWith('/model-runs')).length,1);
});

test('collapse node, groups, notes and canvas double-click quick search work end to end',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft();setup(v,t,{graph});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));
 await v.click(v.container.querySelector('[aria-label="折叠节点 Buffer"]'));
 assert.ok(v.container.querySelector('.gs-model-node.tool').classList.contains('collapsed'));
 await v.click(button(v,'＋ 分组框'));
 await v.click(button(v,'＋ 备注'));
 assert.equal(v.container.querySelectorAll('.gs-model-group').length,1);
 assert.equal(v.container.querySelectorAll('.gs-model-note').length,1);
 await v.event(v.container.querySelector('.gs-model-canvas'),new v.window.MouseEvent('dblclick',{bubbles:true,clientX:200,clientY:200}));
 const searchDialog=v.container.querySelector('[aria-label="快捷添加节点"]');
 assert.ok(searchDialog);
 await v.setInput(searchDialog.querySelector('[aria-label="搜索快捷节点"]'),'Buffer');
 await v.click(searchDialog.querySelector('.gs-model-search-item'));
 assert.equal(v.container.querySelectorAll('.gs-model-node').length,4);
});

test('canvas and node dragging prevents stray text selection while keeping inline inputs selectable',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const graph=draft();setup(v,t,{graph});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));
 const canvasDown=await v.event(v.container.querySelector('.gs-model-canvas'),new v.window.MouseEvent('mousedown',{bubbles:true,cancelable:true,button:0}));
 assert.equal(canvasDown.defaultPrevented,true);
 const labelDown=await v.event(v.container.querySelector('.gs-model-node-label'),new v.window.MouseEvent('mousedown',{bubbles:true,cancelable:true,button:0}));
 assert.equal(labelDown.defaultPrevented,true);
 const inputDown=await v.event(v.container.querySelector('[aria-label="Buffer 缓冲距离"]'),new v.window.MouseEvent('mousedown',{bubbles:true,cancelable:true,button:0}));
 assert.equal(inputDown.defaultPrevented,false);
});

test('stepless canvas pans unboundedly, zooms continuously across [10%,400%], and 回正 recenters',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());setup(v,t,{});
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));
 const stage=v.container.querySelector('.gs-model-scroll');
 const canvasEl=v.container.querySelector('.gs-model-canvas');
 const readout=v.container.querySelector('[aria-label="当前画布缩放"]');
 const resetBtn=v.container.querySelector('[aria-label="回正画布"]');
 assert.equal(readout.textContent,'100%');
 assert.equal(v.container.querySelector('[aria-label="放大画布"]'),null);
 assert.equal(v.container.querySelector('[aria-label="缩小画布"]'),null);

 const ptr=(type,x,y)=>Object.assign(new v.window.MouseEvent(type,{bubbles:true,cancelable:true,button:0,clientX:x,clientY:y}),{pointerId:7});
 await v.event(stage,ptr('pointerdown',300,300));
 await v.event(stage,ptr('pointermove',120,180));
 await v.event(stage,ptr('pointerup',120,180));
 assert.equal(canvasEl.style.transform,'translate3d(-180px, -120px, 0) scale(1)');
 await v.event(stage,ptr('pointerdown',120,180));
 await v.event(stage,ptr('pointermove',420,360));
 await v.event(stage,ptr('pointerup',420,360));
 assert.equal(canvasEl.style.transform,'translate3d(120px, 60px, 0) scale(1)');

 await v.click(resetBtn);
 assert.equal(canvasEl.style.transform,'translate3d(0px, 0px, 0) scale(1)');

 await v.event(stage,new v.window.WheelEvent('wheel',{deltaY:-20,bubbles:true,cancelable:true}));
 assert.equal(readout.textContent,'103%');
 for(let i=0;i<15;i++)await v.event(stage,new v.window.WheelEvent('wheel',{deltaY:-180,bubbles:true,cancelable:true}));
 assert.equal(readout.textContent,'400%');
 for(let i=0;i<30;i++)await v.event(stage,new v.window.WheelEvent('wheel',{deltaY:180,bubbles:true,cancelable:true}));
 assert.equal(readout.textContent,'10%');

 await v.click(resetBtn);
 assert.equal(readout.textContent,'100%');
 assert.equal(canvasEl.style.transform,'translate3d(0px, 0px, 0) scale(1)');
});

test('desktop model interop imports QGIS .model3, surfaces warnings and exports QGIS/ArcGIS/ArcPy files',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());
 const importedGraph=draft();importedGraph.name='Imported QGIS Flow';importedGraph.nodes[0].layer_id='other-project-layer';
 const calls=setup(v,t,{
  graph:draft(),
  desktopImport:{format:'qgis_model3',graph:importedGraph,summary:{mapped_tools:1,unmapped_tools:1},warnings:['未映射的 QGIS 算法：saga:twi']},
  desktopExport:({format})=>format==='arcgis_atbx'
    ?{format,filename:'Saved_draft.atbx',media_type:'application/zip',content_base64:'UEsFBgAAAAAAAAAAAAAAAAAAAAAAAA==',warnings:[]}
    :format==='arcpy_py'
      ?{format,filename:'Saved_draft_arcpy.py',media_type:'text/x-python',content_text:'import arcpy\n',warnings:['自定义工具已加注释']}
      :{format,filename:'Saved_draft.model3',media_type:'application/xml',content_text:'<Option type="Map"/>',warnings:[]},
 });
 const oldCreateUrl=globalThis.URL.createObjectURL,oldRevokeUrl=globalThis.URL.revokeObjectURL;
 const oldClick=v.window.HTMLAnchorElement.prototype.click;
 t.after(()=>{
  globalThis.URL.createObjectURL=oldCreateUrl;globalThis.URL.revokeObjectURL=oldRevokeUrl;
  v.window.HTMLAnchorElement.prototype.click=oldClick;
 });
 const downloads=[];
 globalThis.URL.createObjectURL=blob=>{downloads.push(blob);return 'blob:test';};
 globalThis.URL.revokeObjectURL=()=>{};
 v.window.HTMLAnchorElement.prototype.click=()=>{};
 await v.render(React.createElement(ModelBuilder,{project,contents,onClose(){},onAccepted(){}}));
 const fileInput=v.container.querySelector('input[type="file"]');
 assert.equal(fileInput.getAttribute('accept'),'.json,.model3,.atbx');

 await act(async()=>{
  Object.defineProperty(fileInput,'files',{configurable:true,value:[{name:'flow.model3',size:42,text:async()=>'<Option type="Map"/>'}]});
  fileInput.dispatchEvent(new v.window.Event('change',{bubbles:true}));
 });
 await v.click(button(v,'继续'));
 assert.equal(calls.filter(c=>c.path==='/v1/projects/p/models/import-desktop').length,1);
 assert.equal(v.container.querySelector('[aria-label="模型名称"]').value,'Imported QGIS Flow');
 assert.ok(v.container.querySelector('.gs-model-warnings').textContent.includes('saga:twi'));
 const persisted=JSON.parse(sessionStorage.getItem('geospace-model-draft-p')).graph;
 assert.equal(persisted.nodes[0].layer_id,null);

 await v.click(button(v,'导出 QGIS (.model3)'));
 await v.click(button(v,'导出 ArcGIS (.atbx)'));
 await v.click(button(v,'导出 ArcPy (.py)'));
 assert.deepEqual(
  calls.filter(c=>c.path==='/v1/projects/p/models/export-desktop').map(c=>c.body.format),
  ['qgis_model3','arcgis_atbx','arcpy_py'],
 );
 assert.equal(downloads.length,3);
 assert.ok(v.container.querySelector('.gs-model-warnings').textContent.includes('自定义工具已加注释'));
});
