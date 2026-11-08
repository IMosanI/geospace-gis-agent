import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createToolCatalog} from '../src/workbench/toolCatalog.mjs';
import {resolveInput} from '../src/workbench/toolForm.mjs';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';

const {tools}=JSON.parse(await readFile(new URL('fixtures/registered-tools.json',import.meta.url)));
const catalog=createToolCatalog(tools);
const tool=id=>catalog.find(tool=>tool.id==='vector.'+id);
const select=async(v,element,value)=>act(async()=>{element.value=value;element.dispatchEvent(new v.window.Event('change',{bubbles:true}));});

test('new Analysis entries retain schema annotations when references and optional fields are resolved',()=>{
  for(const id of ['generate_near_table','polygon_neighbors','tabulate_intersection','count_overlaps','update'])assert.equal(tool(id).catalog.boxId,'analysis');
  const schema=tool('tabulate_intersection').input_schema;
  assert.deepEqual(resolveInput(schema,schema.properties.source)['x-geospace-geometry-types'],['MultiPolygon','Polygon']);
  const field=resolveInput(schema,schema.properties.sum_field);
  assert.equal(field.type,'string');
  assert.equal(field['x-geospace-field-source'],'overlay');
  assert.equal(field['x-geospace-numeric-field'],true);
  assert.match(field.title,/分摊/);
  assert.equal(resolveInput(tool('generate_near_table').input_schema,tool('generate_near_table').input_schema.properties.overlay)['x-geospace-label'],'邻近图层');
});

test('polygon table forms filter geometry, select fields from the correct input and clear stale field selections',async t=>{
  const ToolDialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
  const v=await domHarness();t.after(()=>v.cleanup());let submitted;
  globalThis.fetch=async(url,options)=>{const request=JSON.parse(options.body);if(request.method==='POST')submitted=request.body;return {ok:true,json:async()=>({status:200,data:request.path==='/v1/implementations'?{implementations:[]}:{}})};};
  const project={id:'test',layers:[
    {id:'points',name:'Points',resource:{kind:'dataset',id:'points'}},
    {id:'zones',name:'Zones',resource:{kind:'dataset',id:'zones'}},
    {id:'classes',name:'Classes',resource:{kind:'artifact',id:'classes'}}]};
  const contents={points:{kind:'vector',descriptor:{geometry_types:['Point'],fields:[{name:'wrong',type:'string'}]}},
    zones:{kind:'vector',descriptor:{geometry_types:['Polygon'],fields:[{name:'zone',type:'string'}]}},
    classes:{kind:'vector',descriptor:{geometry_types:['MultiPolygon'],fields:[{name:'class',type:'string'},{name:'population',type:'number'}]}}};
  await v.render(React.createElement(ToolDialog,{tool:tool('tabulate_intersection'),project,contents,offset:0,initialLayerId:'points',onClose(){},onAccepted(){}}));
  const controls=()=>[...v.container.querySelectorAll('select')];
  assert.ok(controls().slice(0,2).every(element=>![...element.options].some(option=>option.text==='Points')));
  const fieldControl=caption=>[...v.container.querySelectorAll('label')].find(label=>label.textContent.startsWith(caption)).querySelector('select');
  const zone=()=>fieldControl('分区字段'),category=()=>fieldControl('类别字段'),sum=()=>fieldControl('按交集面积分摊');
  assert.ok([...zone().options].some(option=>option.value==='field:zone'));
  await select(v,controls()[1],'classes');
  assert.deepEqual([...sum().options].map(option=>option.value),['','field:population']);
  assert.ok([...category().options].some(option=>option.value==='field:class'));
  await select(v,zone(),'field:zone');await select(v,category(),'field:class');await select(v,sum(),'field:population');
  await select(v,controls()[1],'zones');
  assert.equal(category().value,'');assert.equal(sum().value,'');assert.equal(zone().value,'field:zone');
  await select(v,controls()[0],'classes');assert.equal(zone().value,'');
  await v.click([...v.container.querySelectorAll('button')].find(button=>button.textContent==='运行分析'));
  assert.equal(submitted.tool_id,'vector.tabulate_intersection');
  assert.deepEqual(submitted.input.source,{kind:'artifact',id:'classes'});
  assert.equal(submitted.input.zone_field,undefined);assert.equal(submitted.input.sum_field,undefined);
});

test('all table-producing tasks offer reports and report viewers show algorithm notes and units',async t=>{
  const TaskPanel=await compileComponent(new URL('../src/workbench/TaskPanel.tsx',import.meta.url),'TaskPanel');
  const Report=await compileComponent(new URL('../src/workbench/AnalysisReportDialog.tsx',import.meta.url),'AnalysisReportDialog');
  const v=await domHarness();t.after(()=>v.cleanup());let opened;
  await v.render(React.createElement(TaskPanel,{tasks:['generate_near_table','polygon_neighbors','tabulate_intersection'].map(id=>({id,status:'succeeded',artifact_id:id,request:{tool_id:'vector.'+id}})),tools,contents:{},notice:'',onReport:id=>opened=id,onResult(){},onDiagnostics(){},onPython(){},onTable(){},onMap(){},onDownload(){},async onCancel(){}}));
  const buttons=[...v.container.querySelectorAll('button')].filter(button=>button.textContent==='查看统计报告');assert.equal(buttons.length,3);
  await v.click(buttons[0]);assert.equal(opened,'generate_near_table');
  globalThis.fetch=async()=>({ok:true,json:async()=>({status:200,data:{type:'DatasetSummary',columns:['distance_m','near_rank'],rows:[{distance_m:50,near_rank:1}],metadata:{operation:'generate_near_table',notes:'距离采用 UTM 投影；单位米。'}}})});
  await v.render(React.createElement(Report,{artifactId:opened,onClose(){}}));
  assert.match(v.container.textContent,/距离采用 UTM 投影/);assert.match(v.container.textContent,/距离（米）/);assert.doesNotMatch(v.container.textContent,/总体标准差/);
});
