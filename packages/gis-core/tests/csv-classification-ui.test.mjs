import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
const Import=await compileComponent(new URL('../src/workbench/FileImportDialog.tsx',import.meta.url),'FileImportDialog');
const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
const Report=await compileComponent(new URL('../src/workbench/AnalysisReportDialog.tsx',import.meta.url),'AnalysisReportDialog');
const Panel=await compileComponent(new URL('../src/workbench/TaskPanel.tsx',import.meta.url),'TaskPanel');
const {tools}=JSON.parse(readFileSync(new URL('fixtures/registered-tools.json',import.meta.url)));
const preview={kind:'csv',driver:'CSV',crs:null,fields:['id','wgs84lon','wgs84lat','marlon','marlat'],row_count:2,preview:[['001','114.9','25.8','115','26']],suggested_x:'wgs84lon',suggested_y:'wgs84lat'};
const button=(v,text)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);
const label=(v,text)=>[...v.container.querySelectorAll('label')].find(l=>l.querySelector('span')?.textContent===text)?.querySelector('input,select');
async function choose(v,element,value){element.value=value;await v.event(element,new v.window.Event('change',{bubbles:true}));}
function reply(data){return {ok:true,json:async()=>({data})};}

test('CSV import requires source CRS, keeps selected WGS84 columns, and submits explicit skip/filter choices',async t=>{
  const v=await domHarness();t.after(()=>v.cleanup());const saved=globalThis.FileReader;t.after(()=>globalThis.FileReader=saved);
  globalThis.FileReader=class {readAsDataURL(){this.result='data:text/csv;base64,eCx5';this.onload();}abort(){this.onabort?.();}};
  const calls=[],imported=[];
  globalThis.fetch=async(url,options)=>{const req=JSON.parse(options.body);calls.push(req);return reply(req.path.endsWith('inspect')?preview:{resource:{kind:'dataset',id:'points'}});};
  await v.render(React.createElement(Import,{file:{name:'poi.csv',size:3},onClose(){},async onImported(data){imported.push(data);}}));
  assert.equal(v.container.querySelector('[aria-label="X / 经度字段"]').value,'wgs84lon');
  assert.ok(button(v,'添加到工程').disabled);
  await v.click(button(v,'WGS84'));
  assert.equal(button(v,'添加到工程').disabled,false);
  await choose(v,v.container.querySelector('[aria-label="Y / 纬度字段"]'),'wgs84lon');assert.ok(button(v,'添加到工程').disabled);
  await choose(v,v.container.querySelector('[aria-label="Y / 纬度字段"]'),'wgs84lat');
  await v.click([...v.container.querySelectorAll('label')].find(l=>l.textContent.includes('跳过无效坐标')).querySelector('input'));
  await v.click([...v.container.querySelectorAll('label')].find(l=>l.textContent.includes('按 WGS84 研究范围')).querySelector('input'));
  assert.ok(button(v,'添加到工程').disabled);
  for(const [i,direction] of ['西','南','东','北'].entries())await v.setInput(v.container.querySelector(`[aria-label="CSV 筛选范围${direction}"]`),String([114,25,116,27][i]));
  await v.click(button(v,'添加到工程'));
  const input=calls.at(-1).body;
  assert.equal(input.source_crs,'EPSG:4326');assert.deepEqual(input.csv,{encoding:'utf-8-sig',delimiter:',',x_field:'wgs84lon',y_field:'wgs84lat',invalid_rows:'skip',filter_bounds:[114,25,116,27]});
  assert.equal(imported.length,1);
});

test('CSV encoding and delimiter changes re-inspect the bytes and clear an earlier source CRS',async t=>{
  const v=await domHarness();t.after(()=>v.cleanup());const saved=globalThis.FileReader;t.after(()=>globalThis.FileReader=saved);
  globalThis.FileReader=class {readAsDataURL(){this.result='data:text/csv;base64,eCx5';this.onload();}abort(){this.onabort?.();}};
  const calls=[];globalThis.fetch=async(url,options)=>{calls.push(JSON.parse(options.body));return reply(preview);};
  const file={name:'chinese.csv',size:3};await v.render(React.createElement(Import,{file,onClose(){},async onImported(){}}));
  await v.click(button(v,'WGS84'));
  await choose(v,v.container.querySelector('[aria-label="CSV 编码"]'),'gb18030');
  assert.equal(calls.at(-1).body.csv.encoding,'gb18030');assert.equal(button(v,'WGS84').getAttribute('aria-pressed'),'false');assert.ok(button(v,'添加到工程').disabled);
  await choose(v,v.container.querySelector('[aria-label="CSV 分隔符"]'),';');assert.equal(calls.at(-1).body.csv.delimiter,';');
});

const layers=[{id:'r',name:'生产指数',resource:{kind:'raster',id:'production'}},{id:'m',name:'共同有效区',resource:{kind:'artifact',id:'composite'}}];
const project={id:'project',layers};const contents={r:{kind:'raster',descriptor:{geometry_types:[],count:1}},m:{kind:'raster',descriptor:{geometry_types:[],count:1}}};
for(const id of ['raster.jenks','raster.governance_grid'])test(id+' submits a formal tool request and exposes its statistics report',async t=>{
  const v=await domHarness();t.after(()=>v.cleanup());const calls=[];
  globalThis.fetch=async(url,options)=>{const req=JSON.parse(options.body);if(req.path==='/v1/implementations')return reply({implementations:[{tool_id:id,id:'python',available:true}]});calls.push(req);return reply({status:'queued'});};
  await v.render(React.createElement(Dialog,{tool:tools.find(t=>t.id===id),project,contents,offset:0,onClose(){},onAccepted(){}}));
  if(id==='raster.jenks'){
    const mask=label(v,'共同有效区栅格（可选）');assert.equal(mask.value,'');await choose(v,mask,'composite');
    await v.setInput(label(v,'分类数'),'3');await v.setInput(label(v,'最大样本数'),'1000');
  }else await v.setInput(label(v,'网格边长（米）'),'2000');
  assert.equal(button(v,'运行分析').disabled,false);await v.click(button(v,'运行分析'));
  const request=calls[0].body;assert.equal(request.tool_id,id);assert.equal(request.implementation_id,'python');
  assert.deepEqual(request.input.source,{kind:'raster',id:'production'});
  if(id==='raster.jenks')assert.deepEqual(request.input.mask,{kind:'artifact',id:'composite'});else assert.equal(request.input.cell_size,2000);
  let opened;
  await v.render(React.createElement(Panel,{tasks:[{id:'task',status:'succeeded',artifact_id:'report',request:{tool_id:id}}],tools,contents:{},notice:'',pythonEnabled:false,onReport:value=>opened=value,onResult(){},onDiagnostics(){},onPython(){},onTable(){},onMap(){},onDownload(){},onCancel(){}}));
  await v.click(button(v,'查看统计报告'));assert.equal(opened,'report');
});

test('report viewer renders embedded raster/vector statistics while preserving document reports',async t=>{
  const v=await domHarness();t.after(()=>v.cleanup());
  for(const [index,artifact] of [{type:'RasterResult',metadata:{report:{columns:['class','upper','count'],rows:[{class:1,upper:.5,count:42}],metadata:{notes:'上界包含'}}}},
    {type:'FeatureCollection',metadata:{report:{columns:['shortboard_count','grids','valid_km2'],rows:[{shortboard_count:1,grids:224,valid_km2:888}]}}},
    {type:'DatasetSummary',columns:['sum'],rows:[{sum:32}],metadata:{notes:'忽略空值'}}].entries()){
    globalThis.fetch=async()=>reply(artifact);
    await v.render(React.createElement(Report,{key:index,artifactId:String(index),onClose(){}}));
    assert.match(v.container.textContent,/1 行结果/);assert.ok(v.container.querySelectorAll('td').length>0);
    if(index===0)assert.match(v.container.textContent,/上界包含/);if(index===1)assert.match(v.container.textContent,/224/);if(index===2)assert.match(v.container.textContent,/32/);
  }
});
