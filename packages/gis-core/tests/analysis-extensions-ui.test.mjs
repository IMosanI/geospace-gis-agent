import test from 'node:test';
import {chartTicks,reportNumericColumns,reportSeries} from '../src/workbench/analysisChart.mjs';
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
  assert.equal(resolveInput(schema,schema.properties.source)['x-geospace-homogeneous-geometry'],true);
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
  await v.render(React.createElement(ToolDialog,{tool:tool('tabulate_intersection'),project,contents,offset:0,initialLayerId:'zones',onClose(){},onAccepted(){}}));
  const controls=()=>[...v.container.querySelectorAll('select')];
  assert.ok(controls().slice(0,2).every(element=>[...element.options].some(option=>option.text==='Points')));
  const fieldControl=caption=>[...v.container.querySelectorAll('label')].find(label=>label.textContent.startsWith(caption)).querySelector('select');
  const zone=()=>fieldControl('分区字段'),category=()=>fieldControl('类别字段'),sum=()=>fieldControl('按交集比例分摊');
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

test('imagery workspace validates enhancement bands and submits majority filtering on the selected classification artifact',async t=>{
  const Workspace=await compileComponent(new URL('../src/workbench/ImageryWorkspace.tsx',import.meta.url),'ImageryWorkspace');
  const v=await domHarness();t.after(()=>v.cleanup());
  const submissions=[];
  globalThis.fetch=async(_url,options)=>{
    const request=JSON.parse(options.body);
    if(request.method==='POST')submissions.push(request.body);
    return {ok:true,json:async()=>({data:request.method==='POST'?{id:'task',status:'queued'}:{implementations:[]}})};
  };
  const raw={kind:'raster',id:'raw-image'},classification={kind:'artifact',id:'classified-image'};
  const layers=[{id:'input',name:'Sentinel',resource:raw},{id:'result',name:'K-Means',resource:classification}];
  const contents={input:{kind:'raster',descriptor:{count:3}},result:{kind:'raster',descriptor:{count:1}}};
  await v.render(React.createElement(Workspace,{entries:catalog,project:{id:'p',layers},contents,selected:'input',onImport(){},onAccepted(){},onViewTask(){}}));
  const field=caption=>[...v.container.querySelectorAll('label')].find(label=>label.textContent.startsWith(caption)).querySelector('input, select');
  const run=()=>[...v.container.querySelectorAll('button')].find(button=>button.textContent==='运行分析');
  for(const toolId of ['raster.percent_stretch','raster.histogram_equalization']){
    await select(v,field('处理工具'),toolId);
    await v.setInput(field('输入波段'),'4');
    assert.ok(run().disabled);
    await v.setInput(field('输入波段'),'2,2');
    assert.ok(run().disabled);
    await v.setInput(field('输入波段'),'3,1');
    await v.click(run());
    assert.equal(submissions.at(-1).tool_id,toolId);
    assert.deepEqual(submissions.at(-1).input.bands,[3,1]);
    assert.deepEqual(submissions.at(-1).input.source,raw);
    if(toolId==='raster.percent_stretch')assert.equal(submissions.at(-1).input.tail_percent,2);
  }
  await select(v,field('处理工具'),'raster.class_majority');
  await select(v,field('输入图层'),classification.id);
  await select(v,field('邻域窗口边长'),'5');
  await v.click(run());
  assert.deepEqual(submissions.at(-1).input,{source:classification,window_size:5,band:1});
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
  await v.click([...v.container.querySelectorAll('button')].find(button=>button.textContent==='图表'));
  assert.equal(v.container.querySelector('svg[role=img]').getAttribute('aria-label'),'距离（米） · 按行比较');
  assert.match(v.container.querySelector('svg').textContent,/50/);
  assert.equal(v.container.querySelector('table'),null);
  await select(v,v.container.querySelector('select'),'histogram');
  assert.match(v.container.textContent,/全部 1 个有效数值/);
  assert.match(v.container.querySelector('svg').textContent,/50：1/);
});

test('report charts preserve negative values, exclude missing values, and bin the full result',()=>{
  const rows=Array.from({length:40},(_,index)=>({district:'D'+index,measure:index-20,empty:null}));
  rows.push({district:'missing',measure:'20',empty:null});
  assert.deepEqual(reportNumericColumns(['district','measure','empty'],rows),['measure']);
  const bars=reportSeries(rows,'measure','district','bars');
  assert.deepEqual(bars.points[0],{label:'D0',value:-20});
  assert.equal(bars.total,40);
  assert.equal(bars.points.length,24);
  assert.deepEqual(reportSeries(rows,'measure','district','bars','desc',2).points.map(point=>point.value),[19,18]);
  assert.deepEqual(chartTicks(-3,18),[-5,0,5,10,15,20]);
  const histogram=reportSeries(rows,'measure','','histogram');
  assert.equal(histogram.points.reduce((sum,bin)=>sum+bin.value,0),40);
  assert.ok(histogram.points.every(bin=>bin.value>0));
  assert.equal(histogram.boundaries.length,histogram.points.length+1);
  assert.ok(histogram.boundaries.every((edge,index)=>index===0||edge>histogram.boundaries[index-1]));
});


test('a lost task acknowledgment is retried using the same key until receipt or explicit rerun',async t=>{
  const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
  const v=await domHarness();t.after(()=>v.cleanup());
  const submissions=[], tasks=new Map(), viewed=[];
  globalThis.fetch=async(_url,options)=>{
    const req=JSON.parse(options.body);
    if(req.method==='GET')return {ok:true,json:async()=>({data:{implementations:[]}})};
    if(req.path.endsWith('/preflight'))return {ok:true,json:async()=>({data:{valid:true,resolved_input:req.body.input,implementation_id:'python',preflight_token:'c'.repeat(64)}})};
    submissions.push(req.body);
    const id='task-'+(tasks.size+1);
    if(!tasks.has(req.body.request_key))tasks.set(req.body.request_key,{id,status:'queued'});
    if(submissions.length===1)throw new DOMException('回执连接超时','TimeoutError');
    return {ok:true,json:async()=>({data:tasks.get(req.body.request_key)})};
  };
  const tool=tools.find(item=>item.id==='vector.frequency');
  const layer={id:'states',name:'州界',resource:{id:'data',kind:'dataset'}};
  const data={states:{kind:'vector',descriptor:{geometry_types:['Polygon'],fields:[{name:'State',type:'string'}]}}};
  await v.render(React.createElement(Dialog,{tool,project:{id:'project',layers:[layer]},contents:data,offset:0,onClose(){},onAccepted(){},onViewTask:id=>viewed.push(id)}));
  const field=[...v.container.querySelectorAll('label')].find(label=>label.textContent.includes('属性字段')).querySelector('select');
  await select(v,field,'field:State');
  const button=text=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);
  await v.click(button('运行分析'));
  assert.equal(tasks.size,1);
  assert.match(v.container.textContent,/重试将沿用本次提交/);
  await v.click(button('重试提交'));
  assert.equal(submissions[0].preflight_token,'c'.repeat(64));
  assert.deepEqual(submissions[0],submissions[1]);
  assert.equal(tasks.size,1);
  assert.match(v.container.textContent,/已提交/);
  assert.equal(button('运行分析'),undefined);
  await v.click(button('查看任务'));
  assert.deepEqual(viewed,['task-1']);
  await v.click(button('再次运行'));
  assert.equal(submissions.length,2);
  await v.click(button('运行分析'));
  assert.equal(tasks.size,2);
  assert.notEqual(submissions[1].request_key,submissions[2].request_key);
});
