import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createToolCatalog,filterToolCatalog} from '../src/workbench/toolCatalog.mjs';
import {referenceGeometryCompatible,resolveInput,validateForm} from '../src/workbench/toolForm.mjs';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';

const {tools}=JSON.parse(await readFile(new URL('fixtures/registered-tools.json',import.meta.url)));
const entries=createToolCatalog(tools),tool=id=>entries.find(tool=>tool.id==='vector.'+id);
const select=async(v,element,value)=>act(async()=>{element.value=value;element.dispatchEvent(new v.window.Event('change',{bubbles:true}));});
const project={id:'test',layers:[
  {id:'points',name:'Points',resource:{kind:'dataset',id:'points'}},
  {id:'lines',name:'Lines',resource:{kind:'dataset',id:'lines'}},
  {id:'zones',name:'Zones',resource:{kind:'dataset',id:'zones'}},
  {id:'mixed',name:'Mixed',resource:{kind:'dataset',id:'mixed'}}]};
const contents={points:{kind:'vector',descriptor:{geometry_types:['Point','MultiPoint'],fields:[{name:'point_value',type:'number'}]}},
  lines:{kind:'vector',descriptor:{geometry_types:['LineString'],fields:[{name:'road_type',type:'string'},{name:'line_value',type:'number'}]}},
  zones:{kind:'vector',descriptor:{geometry_types:['Polygon'],fields:[{name:'zone',type:'string'}]}},
  mixed:{kind:'vector',descriptor:{geometry_types:['Point','LineString'],fields:[]}}};

test('dimension annotations allow homogeneous multipart inputs and reject higher-dimensional classes',()=>{
  const schema=tool('tabulate_intersection').input_schema;
  const overlay=resolveInput(schema,schema.properties.overlay);
  assert.ok(referenceGeometryCompatible(overlay,['Point','MultiPoint'],['Polygon']));
  assert.ok(referenceGeometryCompatible(overlay,['LineString','MultiLineString'],['Polygon']));
  assert.ok(referenceGeometryCompatible(overlay,['Point'],['LineString']));
  assert.equal(referenceGeometryCompatible(overlay,['Polygon'],['Point']),false);
  assert.equal(referenceGeometryCompatible(overlay,['Point','LineString'],['Polygon']),false);
  assert.deepEqual(tool('summarize_nearby').catalog.path,['分析工具','统计分析']);
  assert.ok(filterToolCatalog(entries,'面内点汇总').some(tool=>tool.id==='vector.summarize_within'));
});

test('nearby distances are required, ordered, finite metres and bounded before submitting',()=>{
  const schema=tool('summarize_nearby').input_schema;
  const input={source:{kind:'dataset',id:'a'},overlay:{kind:'dataset',id:'b'}};
  assert.equal(validateForm(schema,{...input,distances:[100,500]},'vector.summarize_nearby'),'');
  for(const distances of [undefined,[],[0],[100001],[200,100],[100,100],[Infinity],[true]])
    assert.notEqual(validateForm(schema,{...input,distances},'vector.summarize_nearby'),'');
});

test('table forms enforce dimensional ordering when the zone layer changes',async t=>{
  const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
  const v=await domHarness();t.after(()=>v.cleanup());
  globalThis.fetch=async()=>({ok:true,json:async()=>({status:200,data:{implementations:[]}})});
  await v.render(React.createElement(Dialog,{tool:tool('tabulate_intersection'),project,contents,initialLayerId:'zones',offset:0,onClose(){},onAccepted(){}}));
  const controls=()=>[...v.container.querySelectorAll('select')];
  assert.deepEqual([...controls()[0].options].map(option=>option.text),['选择图层','Points','Lines','Zones']);
  await select(v,controls()[0],'points');
  assert.deepEqual([...controls()[1].options].map(option=>option.text),['选择图层','Points']);
  assert.equal([...v.container.querySelectorAll('button')].find(button=>button.textContent==='运行分析').disabled,true);
  await select(v,controls()[1],'points');
  assert.equal([...v.container.querySelectorAll('button')].find(button=>button.textContent==='运行分析').disabled,false);
});

test('within and nearby forms select point or line summaries and keep fields tied to the summary layer',async t=>{
  const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
  const v=await domHarness();t.after(()=>v.cleanup());let submitted;
  globalThis.fetch=async(url,options)=>{const request=JSON.parse(options.body);if(request.method==='POST')submitted=request.body;return {ok:true,json:async()=>({status:200,data:{implementations:[]}})};};
  for(const id of ['summarize_within','summarize_nearby']){
    await v.render(React.createElement(Dialog,{key:id,tool:tool(id),project,contents,initialLayerId:'zones',offset:0,onClose(){},onAccepted(){}}));
    const controls=()=>[...v.container.querySelectorAll('select')];
    if(id==='summarize_within')assert.deepEqual([...controls()[0].options].map(option=>option.text),['选择图层','Zones']);
    else assert.ok([...controls()[0].options].some(option=>option.text==='Points'));
    assert.deepEqual([...controls()[1].options].map(option=>option.text),['选择图层','Points','Lines','Zones']);
    await select(v,controls()[1],'lines');
    assert.deepEqual([...controls()[2].options].map(option=>option.value),['','field:line_value']);
    await select(v,controls()[2],'field:line_value');
    await select(v,controls()[1],'points');assert.equal(controls()[2].value,'');
    await select(v,controls()[2],'field:point_value');
    if(id==='summarize_nearby'){
      const distances=[...v.container.querySelectorAll('label')].find(label=>label.textContent.startsWith('邻近距离列表')).querySelector('input');
      await v.setInput(distances,'100, 500');
    }
    assert.match(v.container.textContent,/均值、最值和总体标准差/);
    await v.click([...v.container.querySelectorAll('button')].find(button=>button.textContent==='运行分析'));
    assert.equal(submitted.tool_id,'vector.'+id);
    assert.equal(submitted.input.overlay.id,'points');assert.equal(submitted.input.field,'point_value');
    assert.equal(submitted.input.keep_all,true);assert.equal(submitted.input.proportional,true);
    if(id==='summarize_nearby')assert.deepEqual(submitted.input.distances,[100,500]);
  }
});

test('table report headers distinguish point counts and intersected lengths and explain the percentage basis',async t=>{
  const Report=await compileComponent(new URL('../src/workbench/AnalysisReportDialog.tsx',import.meta.url),'AnalysisReportDialog');
  const v=await domHarness();t.after(()=>v.cleanup());
  for(const [id,column,label] of [['points','point_count','点数'],['lines','length_m','相交长度（米）']]){
    globalThis.fetch=async()=>({ok:true,json:async()=>({status:200,data:{type:'DatasetSummary',columns:[column,'percentage','apportioned_sum'],rows:[{[column]:10,percentage:50,apportioned_sum:30}],metadata:{operation:'tabulate_intersection',notes:'百分比以类别总量为分母。'}}})});
    await v.render(React.createElement(Report,{artifactId:id,onClose(){}}));
    assert.match(v.container.textContent,new RegExp(label.replace(/[（）]/g,'\\$&')));
    assert.match(v.container.textContent,/类别总量/);assert.match(v.container.textContent,/比例分摊合计/);
    assert.doesNotMatch(v.container.textContent,/面积占比|共享边长/);
  }
});
