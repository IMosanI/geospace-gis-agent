import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
import {algebraFormError,gridError,gridDefaults,rasterGridBounds} from '../src/workbench/rasterGridForm.mjs';
const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
const Inspector=await compileComponent(new URL('../src/workbench/modelBuilder/ModelInspector.tsx',import.meta.url),'ModelInspector');
const tools=JSON.parse(readFileSync(new URL('./fixtures/registered-tools.json',import.meta.url))).tools;
const layers=['A','B'].map(id=>({id,name:'栅格'+id,resource:{kind:'raster',id:'r'+id,version:'v1'}}));
const project={id:'project',layers};
const descriptor={count:1,width:2,height:2,crs:'EPSG:32650',bounds:[114.6,25.6,115.1,26],transform:[200,0,269000,0,-200,2870500]};
const contents=Object.fromEntries(layers.map(l=>[l.id,{kind:'raster',descriptor:structuredClone(descriptor)}]));
async function setup(t,id='raster.calculator',overrides={}){
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[],accepted=[];
 globalThis.fetch=async(url,options)=>{const req=JSON.parse(options.body);if(req.path.endsWith('/preflight'))return {ok:true,json:async()=>({data:{valid:true,resolved_input:req.body.input,implementation_id:req.body.implementation_id,preflight_token:'c'.repeat(64)}})};calls.push(req);return {ok:true,json:async()=>({data:{status:'queued'}})};};
 const props={tool:tools.find(t=>t.id===id),project,contents,offset:0,onClose:()=>{},onAccepted:()=>accepted.push(true),...overrides};
 await v.render(React.createElement(Dialog,props));
 const byLabel=text=>v.container.querySelector(`[aria-label="${text}"]`);
 const choose=async(text,value)=>{const element=byLabel(text);element.value=value;await v.event(element,new v.window.Event('change',{bubbles:true}));};
 const textarea=async value=>{const e=byLabel('栅格表达式');Object.getOwnPropertyDescriptor(v.window.HTMLTextAreaElement.prototype,'value').set.call(e,value);await v.event(e,new v.window.Event('input',{bubbles:true}));};
 const button=text=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);
 return {v,props,calls,accepted,byLabel,choose,textarea,button};
}
test('legacy B1 calculator remains a valid service request and catches unknown bands before submit',async t=>{
 const e=await setup(t);await e.textarea('B2+1');assert.match(e.v.container.textContent,/未知波段：B2/);assert.ok(e.button('运行分析').disabled);
 await e.textarea('B1+1e-7');assert.equal(e.button('运行分析').disabled,false);await e.v.click(e.button('运行分析'));
 assert.equal(e.calls.length,1);assert.equal(e.calls[0].body.input.band,undefined);assert.equal(e.calls[0].body.input.expression,'B1+1e-7');assert.equal(e.calls[0].body.implementation_id,'python');assert.equal(e.accepted.length,1);
});
test('named multi-layer editor submits selected resources, bands and formula without a hidden single source',async t=>{
 const e=await setup(t);await e.choose('栅格计算输入方式','multiple');await e.v.setInput(e.byLabel('图层变量名 1'),'P');
 await e.v.click(e.button('＋ 添加计算图层'));await e.v.setInput(e.byLabel('图层变量名 2'),'L');await e.choose('计算图层 2','raster:rB');await e.textarea('(P+L)/2');
 await e.v.click(e.button('运行分析'));const input=e.calls[0].body.input;
 assert.equal(input.source,undefined);assert.deepEqual(input.rasters,[{kind:'raster',id:'rA',alias:'P',band:1},{kind:'raster',id:'rB',alias:'L',band:1}]);
});
test('different grids block implicit resampling; reference selection resolves it explicitly',async t=>{
 const changed=structuredClone(contents);changed.B.descriptor.transform[0]=100;
 const e=await setup(t,'raster.calculator',{contents:changed});await e.choose('栅格计算输入方式','multiple');await e.v.click(e.button('＋ 添加计算图层'));await e.choose('计算图层 2','raster:rB');await e.textarea('R1+R2');
 assert.match(e.v.container.textContent,/网格不一致/);assert.ok(e.button('运行分析').disabled);
 await e.choose('目标网格方式','reference');await e.choose('参考栅格','raster:rB');await e.choose('重采样方法','average');await e.v.click(e.button('运行分析'));
 assert.deepEqual(e.calls[0].body.input.reference,{kind:'raster',id:'rB'});assert.equal(e.calls[0].body.input.resampling,'average');assert.equal(e.calls[0].body.input.grid,undefined);
});
test('exact grid editor exposes CRS, origin, bounds, dimensions and valid coverage',async t=>{
 const e=await setup(t,'raster.align');assert.match(e.v.container.textContent,/2 行 × 2 列/);
 await e.v.setInput(e.byLabel('目标网格像元大小'),'150');assert.ok(e.button('运行分析').disabled);assert.match(e.v.container.textContent,/正整数倍/);
 await e.v.setInput(e.byLabel('目标网格像元大小'),'100');await e.v.setInput(e.byLabel('有效源覆盖比例'),'0.5');assert.match(e.v.container.textContent,/4 行 × 4 列/);
 await e.v.click(e.button('运行分析'));const input=e.calls[0].body.input;
 assert.deepEqual(input.grid,{crs:'EPSG:32650',bounds:[269000,2870100,269400,2870500],cell_size:100});assert.equal(input.minimum_valid_coverage,.5);
});
test('switching from custom grid to reference drops stale bounds and removed layers disable submission',async t=>{
 const e=await setup(t,'raster.align');await e.choose('目标网格方式','reference');await e.choose('参考栅格','raster:rB');
 await e.v.render(React.createElement(Dialog,{...e.props,project:{...project,layers:[layers[0]]}}));assert.match(e.v.container.textContent,/参考栅格已失效/);assert.ok(e.button('运行分析').disabled);
 await e.v.render(React.createElement(Dialog,e.props));await e.v.click(e.button('运行分析'));assert.equal(e.calls[0].body.input.grid,undefined);
});
test('duplicate names, unavailable bands and unused bindings have actionable errors',()=>{
 const base={rasters:[{kind:'raster',id:'rA',alias:'P',band:1},{kind:'raster',id:'rB',alias:'L',band:1}],expression:'P+L'};
 assert.equal(algebraFormError(base,layers,contents),'');
 assert.match(algebraFormError({...base,rasters:base.rasters.map(r=>({...r,alias:'P'}))},layers,contents),/重复/);
 assert.match(algebraFormError({...base,rasters:base.rasters.map(r=>({...r,band:2}))},layers,contents),/波段/);
 assert.match(algebraFormError({...base,expression:'P'},layers,contents),/未使用/);
 assert.equal(gridError({crs:'EPSG:32650',bounds:[0,0,2000,2000],cell_size:.1}),'');
});
test('grid defaults use native affine coordinates and dimensions, never WGS84 display bounds',()=>{
 assert.deepEqual(gridDefaults(descriptor).bounds,[269000,2870100,269400,2870500]);
 assert.deepEqual(rasterGridBounds({...descriptor,transform:[200,10,269000,10,-200,2870500]}),[269000,2870100,269420,2870520]);
});
test('model inspector lists raster resources for named inputs instead of vector checkboxes',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const changed=[];
 const tool=tools.find(t=>t.id==='raster.calculator');
 const node={id:'calc',kind:'tool',tool_id:tool.id,label:'计算',parameters:{expression:'R1'}};
 await v.render(React.createElement(Inspector,{node,graph:{nodes:[node],edges:[]},catalog:[{...tool,ports:[],reference_lists:['rasters']}],project,contents,issues:[],onChange:n=>changed.push(n),onDisconnect:()=>{},onConnect:()=>{},onDelete:()=>{},onKeep:()=>{}}));
 await v.click([...v.container.querySelectorAll('button')].find(b=>b.textContent==='＋ 添加输入'));
 assert.deepEqual(changed.at(-1).parameters.rasters[0],{alias:'R1',band:1});assert.equal(changed.at(-1).parameters.source,undefined);
});

test('alignment locks nearest and zero coverage for QA only, preserving continuous-band choices',async t=>{
 const labeled=structuredClone(contents);
 Object.assign(labeled.A.descriptor,{count:2,bands:[{index:1,name:'green'},{index:2,name:'QA_PIXEL'}]});
 const e=await setup(t,'raster.align',{contents:labeled});
 assert.equal(e.byLabel('重采样方法').value,'average');
 await e.v.setInput(e.byLabel('有效源覆盖比例'),'0.5');
 await e.v.setInput(e.byLabel('输入波段'),'2');
 assert.ok(e.byLabel('重采样方法').disabled);assert.equal(e.byLabel('重采样方法').value,'nearest');assert.equal(e.byLabel('有效源覆盖比例'),null);
 assert.match(e.v.container.textContent,/分类或质量掩膜/);
 await e.v.setInput(e.byLabel('输入波段'),'1');
 assert.equal(e.byLabel('重采样方法').disabled,false);
 assert.equal(e.byLabel('有效源覆盖比例').value,'0.5');
 await e.v.setInput(e.byLabel('输入波段'),'2');
 await e.v.click(e.button('运行分析'));assert.equal(e.calls[0].body.input.resampling,'nearest');
 assert.equal(e.calls[0].body.input.minimum_valid_coverage,0);
});

test('explicit continuous analytical derivatives do not become class rasters because of a filename', async () => {
  const {isDiscreteBand}=await import('../src/workbench/rasterGridForm.mjs');
  const descriptor={count:1,name:'Water_mask',role:'generic',bands:[{index:1,name:'Interpolated binary proportion (continuous)'}],provenance:{spectral:{continuous_semantics:'interpolated_binary_fraction',mask_indices:[]}}};
  assert.equal(isDiscreteBand(descriptor,1),false);
  assert.equal(isDiscreteBand({...descriptor,role:'mask'},1),true);
  assert.equal(isDiscreteBand({...descriptor,provenance:{spectral:{mask_indices:[1]}}},1),true);
});

test('shared grid forms accept a full DEM grid',()=>{
  const grid={crs:'EPSG:32648',bounds:[400000,3100000,492160,3207520],cell_size:30};
  const input={source:layers[0].resource,band:1,grid,expression:'B1*2'};
  assert.equal(gridError(grid),'');
  assert.equal(algebraFormError(input,layers,contents,true),'');
  assert.equal(algebraFormError(input,layers,contents),'');
  assert.equal(gridError({...grid,cell_size:1}),'');
  assert.match(gridError({...grid,cell_size:0.00001}),/GeoTIFF/);
});
