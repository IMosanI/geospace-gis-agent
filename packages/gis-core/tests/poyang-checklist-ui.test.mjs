import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
import {FIELD_LABELS,OPTION_LABELS} from '../src/workbench/modelBuilder/referencePorts.mjs';
import {parseCategoryLabels,validateCartographyForm} from '../src/workbench/toolForm.mjs';
import {createToolCatalog} from '../src/workbench/toolCatalog.mjs';

const {tools}=JSON.parse(readFileSync(new URL('fixtures/registered-tools.json',import.meta.url)));
const catalog=createToolCatalog(tools);
const byId=id=>tools.find(t=>t.id===id);
const button=(v,text)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);

test('ISS-02 & ISS-07: TaskPanel exposes reports for class_majority/stats and AnalysisReport formats pct and defaults category to label with uniform axis ticks',async t=>{
  const TaskPanel=await compileComponent(new URL('../src/workbench/TaskPanel.tsx',import.meta.url),'TaskPanel');
  const Report=await compileComponent(new URL('../src/workbench/AnalysisReportDialog.tsx',import.meta.url),'AnalysisReportDialog');
  const v=await domHarness();t.after(()=>v.cleanup());
  let opened;
  await v.render(React.createElement(TaskPanel,{
    tasks:[
      {id:'t1',status:'succeeded',artifact_id:'a1',request:{tool_id:'raster.class_majority'}},
      {id:'t2',status:'succeeded',artifact_id:'a2',request:{tool_id:'raster.stats'}},
    ],
    tools,contents:{},notice:'',pythonEnabled:false,onReport:id=>{opened=id;},onResult(){},onDiagnostics(){},onPython(){},onTable(){},onMap(){},onDownload(){},async onCancel(){},
  }));
  const reportBtns=[...v.container.querySelectorAll('button')].filter(b=>b.textContent==='查看统计报告');
  assert.equal(reportBtns.length,2);
  await v.click(reportBtns[0]);
  assert.equal(opened,'a1');

  globalThis.fetch=async()=>({ok:true,json:async()=>({data:{
    type:'RasterResult',
    metadata:{report:{columns:['code','label','pixel_count','share_pct'],rows:[
      {code:0,label:'持续非水体',pixel_count:14000,share_pct:74.61124701205419},
      {code:3,label:'稳定水体',pixel_count:4765,share_pct:25.38875298794581},
    ]}},
  }})});
  await v.render(React.createElement(Report,{artifactId:'a1',onClose(){}}));
  assert.match(v.container.textContent,/74\.61/);
  assert.doesNotMatch(v.container.textContent,/74\.611247/);

  await v.click(button(v,'图表'));
  const catSelect=v.container.querySelectorAll('select')[2];
  assert.equal(catSelect.value,'label');
  const svgText=v.container.querySelector('svg').textContent;
  assert.match(svgText,/持续非水体/);
  // Max value is 14,000 (< 100,000), so axis ticks use uniform numeric notation without mixed "1万" + "5000".
  assert.doesNotMatch(svgText,/1万/);
});

test('ISS-03 & ISS-08: LayerList renders batch toolbar/grouping and ImageryWorkspace links cloud catalogs',async t=>{
  const LayerList=await compileComponent(new URL('../src/workbench/LayerList.tsx',import.meta.url),'LayerList');
  const ImageryWorkspace=await compileComponent(new URL('../src/workbench/ImageryWorkspace.tsx',import.meta.url),'ImageryWorkspace');
  const v=await domHarness();t.after(()=>v.cleanup());
  const batches=[];
  const layers=[
    {id:'l1',name:'S2影像',visible:true,resource:{kind:'raster',id:'r1'},style:{color:'#fff'}},
    {id:'l2',name:'MNDWI指数',visible:true,resource:{kind:'artifact',id:'r2'},style:{color:'#fff'}},
    {id:'l3',name:'Otsu二值水体',visible:false,resource:{kind:'artifact',id:'r3'},style:{color:'#fff'}},
    {id:'l4',name:'变化转移矩阵',visible:false,resource:{kind:'artifact',id:'r4'},style:{color:'#fff'}},
  ];
  const contents={
    l1:{kind:'raster',descriptor:{role:'generic',count:6}},
    l2:{kind:'raster',descriptor:{role:'mndwi',count:1}},
    l3:{kind:'raster',descriptor:{role:'mask',count:1}},
    l4:{kind:'raster',descriptor:{role:'classification',count:1}},
  };
  await v.render(React.createElement(LayerList,{
    layers,contents,selected:'l2',canRebind:false,onSelect(){},onChange(){},
    onBatchVisibility:vis=>batches.push(vis),
    onMove(){},onLocate(){},onTable(){},onStyle(){},onRebind(){},onExport(){},onRemove(){},sourceStatus:()=>null,
  }));
  await v.click(button(v,'全部隐藏'));
  assert.deepEqual(batches.at(-1),{l1:false,l2:false,l3:false,l4:false});
  await v.click(button(v,'仅看当前'));
  assert.deepEqual(batches.at(-1),{l1:false,l2:true,l3:false,l4:false});
  await v.click(button(v,'分组'));
  assert.ok(v.container.querySelectorAll('.gs-layer-group').length>=3);

  const cloudTargets=[];
  await v.render(React.createElement(ImageryWorkspace,{
    entries:catalog.filter(t=>t.catalog?.boxId==='imagery'),
    project:{id:'p',layers:[]},contents:{},
    onImport(){},onAccepted(){},onViewTask(){},
    onOpenCloud:s=>cloudTargets.push(s),geeEnabled:true,stacEnabled:true,
  }));
  await v.click(button(v,'从 Earth Engine 获取'));
  await v.click(button(v,'从 STAC 获取'));
  assert.deepEqual(cloudTargets,['gee','stac']);
});

test('ISS-03, ISS-05 & ISS-06: ToolDialog publish_layer toggle + bbox grid + date inputs, EarthEngineWorkspace compact selects, and map.raster category_labels',async t=>{
  const ToolDialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
  const EarthEngineWorkspace=await compileComponent(new URL('../src/workbench/EarthEngineWorkspace.tsx',import.meta.url),'EarthEngineWorkspace');
  const v=await domHarness();t.after(()=>v.cleanup());
  const submissions=[];
  globalThis.fetch=async(_url,options)=>{
    const req=JSON.parse(options.body);
    if(req.path.endsWith('/preflight'))return {ok:true,json:async()=>({data:{valid:true,resolved_input:req.body.input,implementation_id:req.body.implementation_id,preflight_token:'c'.repeat(64)}})};
    if(req.method==='POST')submissions.push(req.body);
    if(req.path==='/v1/implementations')return {ok:true,json:async()=>({data:{implementations:[]}})};
    if(req.path==='/v1/earthengine/catalog')return {ok:true,json:async()=>({data:{datasets:[{id:'COPERNICUS/S2_SR_HARMONIZED',name:'Sentinel-2'}],status:{project_configured:true,sdk_available:true}}})};
    if(req.path.endsWith('/scenes'))return {ok:true,json:async()=>({data:{scenes:[]}})};
    return {ok:true,json:async()=>({data:{id:'task-1',status:'queued'}})};
  };

  const rasterLayer={id:'r1',name:'S2',resource:{kind:'raster',id:'r1'}};
  const contents={r1:{kind:'raster',descriptor:{count:6,bounds:[115.8,28.8,116.7,29.5]}}};
  await v.render(React.createElement(ToolDialog,{tool:byId('raster.clip'),project:{id:'p',layers:[rasterLayer]},contents,offset:0,onClose(){},onAccepted(){}}));
  assert.ok(v.container.querySelector('.gs-bbox-grid'));
  const pubCheckbox=v.container.querySelector('.gs-tool-publish-toggle input[type="checkbox"]');
  assert.equal(pubCheckbox.checked,true);
  await v.click(pubCheckbox);
  await v.click(button(v,'运行分析'));
  assert.equal(submissions.at(-1).publish_layer,false);

  // Also test earthengine.s2_composite date inputs & Mean suffix
  const s2Tool={
    id:'earthengine.s2_composite',name:'GEE 区域无云合成',description:'',output_kind:'RasterResult',
    input_schema:{type:'object',required:['bbox','start','end'],properties:{
      bbox:{type:'array',minItems:4,maxItems:4,prefixItems:[{type:'number'},{type:'number'},{type:'number'},{type:'number'}]},
      start:{type:'string',format:'date'},end:{type:'string',format:'date'},
      reducer:{type:'string',enum:['median','mean','p25'],default:'median'},
    }},
  };
  await v.render(React.createElement(ToolDialog,{tool:s2Tool,project:{id:'p',layers:[]},contents:{},offset:0,onClose(){},onAccepted(){}}));
  const dateInputs=[...v.container.querySelectorAll('input[type="date"]')];
  assert.equal(dateInputs.length,2);
  assert.ok(dateInputs.every(el=>el.getAttribute('placeholder')==='YYYY-MM-DD'));
  assert.match(v.container.textContent,/均值合成 \(Mean\)/);

  // EarthEngineWorkspace disables composite until extent + dates filled
  await v.render(React.createElement(EarthEngineWorkspace,{projectId:'p',onAccepted(){}}));
  assert.equal(button(v,'合成多波段影像并加入地图').disabled,true);

  // map.raster category_labels validation & parsing
  assert.deepEqual(parseCategoryLabels('0=持续非水体\n3=稳定水体'),{value:{'0':'持续非水体','3':'稳定水体'}});
  const mapTool=byId('map.raster');
  assert.equal(validateCartographyForm(mapTool.input_schema,{source:{kind:'raster',id:'r1'},categorical:true,category_labels:{'0':'非水体','1':'水体'}},'map.raster',[],{source:[rasterLayer.resource]},6),'');
  assert.match(validateCartographyForm(mapTool.input_schema,{source:{kind:'raster',id:'r1'},categorical:true,category_labels:{bad:'标签'}},'map.raster',[],{source:[rasterLayer.resource]},6),/有限数值/);
});

test('ISS-07: ModelCanvas zoom/fit controls respond cleanly and notes toggle layering; referencePorts translates negative_reflectance',async t=>{
  assert.equal(FIELD_LABELS.negative_reflectance,'负反射率处理');
  assert.equal(OPTION_LABELS.mask,'屏蔽负反射率像元');
  const ModelCanvas=await compileComponent(new URL('../src/workbench/modelBuilder/ModelCanvas.tsx',import.meta.url),'ModelCanvas');
  const v=await domHarness();t.after(()=>v.cleanup());
  const graph={
    version:1,name:'Zoom test',
    nodes:[
      {id:'n1',kind:'input',label:'Input',position:{x:100,y:100}},
      {id:'n2',kind:'output',label:'Output',position:{x:900,y:600}},
    ],
    edges:[],groups:[],
    notes:[{id:'note1',title:'说明',text:'备注正文',color:'amber',position:{x:850,y:580},size:{width:220,height:120}}],
  };
  await v.render(React.createElement(ModelCanvas,{
    graph,catalog:[],layers:[],contents:{},layerKinds:{},issues:[],selected:null,selectedIds:[],armed:null,
    statuses:{},rawStepStatuses:{},outputsByNode:{},
    onSelect(){},onSelectMany(){},onMoveNodes(){},onChangeNode(){},onArm(){},onConnect(){},onDisconnect(){},
    onRemoveEdge(){},onRemoveNodes(){},onDuplicateNodes(){},onSpawnFromMenu(){},onSpawnInputForPort(){},
    onExtractParam(){},onOpenInspector(){},onUpdateGroup(){},onRemoveGroup(){},onWrapGroup(){},onUpdateNote(){},onRemoveNote(){},
    onShowResult(){},onDownloadArtifact(){},onError(){},
  }));
  const stage=v.container.querySelector('.gs-model-scroll');
  const zoomReadout=v.container.querySelector('[aria-label="当前画布缩放"]');
  const resetBtn=v.container.querySelector('[aria-label="回正画布"]');
  assert.equal(zoomReadout.textContent,'100%');
  await v.event(stage,new v.window.WheelEvent('wheel',{deltaY:50,bubbles:true,cancelable:true}));
  assert.equal(zoomReadout.textContent,'92%');

  await v.click(resetBtn);
  assert.notEqual(zoomReadout.textContent,'100%');
  assert.notEqual(zoomReadout.textContent,'92%');

  const noteEl=v.container.querySelector('.gs-model-note');
  assert.equal(noteEl.classList.contains('sent-back'),false);
  await v.click(v.container.querySelector('[aria-label="置底备注 说明"]'));
  assert.equal(noteEl.classList.contains('sent-back'),true);
  await v.click(v.container.querySelector('[aria-label="置顶备注 说明"]'));
  assert.equal(noteEl.classList.contains('sent-back'),false);
});
