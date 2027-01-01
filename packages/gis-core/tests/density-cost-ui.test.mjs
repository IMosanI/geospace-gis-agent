import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
import {densityCostError,metricGridDefaults} from '../src/workbench/densityCostForm.mjs';
const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
const Import=await compileComponent(new URL('../src/workbench/FileImportDialog.tsx',import.meta.url),'FileImportDialog');
const {tools}=JSON.parse(readFileSync(new URL('fixtures/registered-tools.json',import.meta.url)));
const point={id:'p',name:'设施',resource:{kind:'dataset',id:'points'}},line={id:'l',name:'道路',resource:{kind:'dataset',id:'roads'}},raster={id:'r',name:'阻力',resource:{kind:'raster',id:'cost'}};
const project={id:'project',layers:[point,line,raster]};
const contents={p:{kind:'vector',descriptor:{geometry_types:['Point'],bbox:[114.7,25.7,114.8,25.8],fields:[{name:'weight',type:'string'}]}},l:{kind:'vector',descriptor:{geometry_types:['LineString'],fields:[{name:'fclass',type:'string'},{name:'TimeCost',type:'number'}]}},r:{kind:'raster',descriptor:{count:1}}};
const reply=data=>({ok:true,json:async()=>({data})});
const button=(v,text)=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);
const input=(v,label)=>v.container.querySelector(`[aria-label="${label}"]`);
async function choose(v,label,value){const e=input(v,label);e.value=value;await v.event(e,new v.window.Event('change',{bubbles:true}));}

test('metric defaults choose local UTM and exact whole-cell bounds',()=>{
 const grid=metricGridDefaults([114.7,25.7,114.8,25.8]);assert.equal(grid.crs,'EPSG:32650');assert.equal(grid.cell_size,100);
 assert.equal((grid.bounds[2]-grid.bounds[0])%100,0);
 assert.equal(densityCostError('raster.kernel_density',{source:point.resource,grid,radius:1500},project,contents),'');
 assert.match(densityCostError('raster.kernel_density',{source:line.resource,grid,radius:1500},project,contents),/设施点/);
});
test('KDE UI retains metric reference, explicit weight, radius and density unit',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[];globalThis.fetch=async(url,options)=>{const r=JSON.parse(options.body);if(r.path.endsWith('/preflight'))return reply({valid:true,resolved_input:r.body.input,implementation_id:'python',preflight_token:'a'.repeat(64)});calls.push(r);return reply({status:'queued'});};
 await v.render(React.createElement(Dialog,{tool:tools.find(t=>t.id==='raster.kernel_density'),project,contents,offset:0,onClose(){},onAccepted(){}}));
 assert.equal(input(v,'分析矢量图层').options.length,2);await choose(v,'核密度权重字段','weight');
 await v.setInput(input(v,'搜索半径（米）'),'1500');await choose(v,'密度面积单位','m2');
 await v.click(button(v,'运行分析'));const request=calls[0].body;
 assert.equal(request.tool_id,'raster.kernel_density');assert.deepEqual(request.input.source,point.resource);assert.deepEqual(request.input.reference,raster.resource);
 assert.equal(request.input.weight_field,'weight');assert.equal(request.input.area_unit,'m2');
});
test('road UI submits class mappings and clears stale class field on numeric mode switch',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[];globalThis.fetch=async(url,options)=>{const r=JSON.parse(options.body);if(r.path.endsWith('/preflight'))return reply({valid:true,resolved_input:r.body.input,implementation_id:'python',preflight_token:'a'.repeat(64)});calls.push(r);return reply({status:'queued'});};
 await v.render(React.createElement(Dialog,{tool:tools.find(t=>t.id==='raster.road_cost'),project,contents,offset:0,onClose(){},onAccepted(){}}));
 await choose(v,'道路赋值方式','class');assert.ok(button(v,'运行分析').disabled);await choose(v,'道路赋值字段','fclass');
 await v.click(button(v,'运行分析'));assert.equal(calls[0].body.input.class_costs.motorway,.06);assert.equal(calls[0].body.input.class_field,'fclass');
 await v.click(button(v,'再次运行'));await choose(v,'道路赋值方式','numeric');await choose(v,'道路赋值字段','TimeCost');await v.click(button(v,'运行分析'));
 assert.equal(calls[1].body.input.cost_field,'TimeCost');assert.equal(calls[1].body.input.class_field,undefined);assert.equal(calls[1].body.input.class_costs,undefined);
});
test('distance UI binds raster and point inputs with explicit limits and connectivity',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[];globalThis.fetch=async(url,options)=>{const r=JSON.parse(options.body);if(r.path.endsWith('/preflight'))return reply({valid:true,resolved_input:r.body.input,implementation_id:'python',preflight_token:'a'.repeat(64)});calls.push(r);return reply({status:'queued'});};
 await v.render(React.createElement(Dialog,{tool:tools.find(t=>t.id==='raster.cost_distance'),project,contents,offset:0,onClose(){},onAccepted(){}}));
 await choose(v,'成本邻域','4');await v.setInput(input(v,'最大累计成本（秒，可选）'),'600');await v.click(button(v,'运行分析'));
 assert.deepEqual(calls[0].body.input,{source:point.resource,cost:raster.resource,band:1,connectivity:4,allow_corner_cutting:false,maximum_cost:600});
});
test('road UI combines multiple vector batches as declared references and removes a newly selected primary from overlays',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[];
 globalThis.fetch=async(url,options)=>{const r=JSON.parse(options.body);if(r.path.endsWith('/preflight'))return reply({valid:true,resolved_input:r.body.input,implementation_id:'python',preflight_token:'a'.repeat(64)});calls.push(r);return reply({status:'queued'});};
 const extra={id:'other',name:'道路2',resource:{kind:'dataset',id:'roads2'}};
 await v.render(React.createElement(Dialog,{tool:tools.find(t=>t.id==='raster.road_cost'),project:{...project,layers:[...project.layers,extra]},contents:{...contents,other:contents.l},offset:0,onClose(){},onAccepted(){}}));
 await v.click(input(v,'叠加道路批次 道路2'));await v.click(button(v,'运行分析'));
 assert.deepEqual(calls[0].body.input.overlays,[extra.resource]);
 await v.click(button(v,'再次运行'));await choose(v,'分析矢量图层','dataset:roads2');await v.click(button(v,'运行分析'));
 assert.deepEqual(calls[1].body.input.overlays,[]);assert.deepEqual(calls[1].body.input.source,extra.resource);
});
test('bounded vector imports expose a second explicit batch and never close after a partial import',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const saved=globalThis.FileReader;t.after(()=>globalThis.FileReader=saved);
 globalThis.FileReader=class{readAsDataURL(){this.result='data:application/octet-stream;base64,AAAA';this.onload();}abort(){this.onabort?.();}};
 const calls=[],added=[];let closed=0;
 globalThis.fetch=async(url,options)=>{const req=JSON.parse(options.body);calls.push(req);if(req.path.endsWith('inspect'))return reply({kind:'vector',layers:[{name:'roads',feature_count:13000,crs:'EPSG:32650',driver:'GPKG'}]});const second=req.body.feature_offset===10000;return reply({descriptor:{name:'Roads',feature_count:second?3000:10000},resource:{kind:'dataset',id:second?'two':'one'},has_more:!second,next_offset:second?null:10000});};
 await v.render(React.createElement(Import,{file:{name:'roads.gpkg',size:3},onClose(){closed++;},async onImported(r){added.push(r);}}));
 await v.click([...v.container.querySelectorAll('label')].find(l=>l.textContent.includes('分批导入大矢量')).querySelector('input'));
 await v.click(button(v,'添加到工程'));assert.equal(added.length,1);assert.equal(closed,0);assert.match(v.container.textContent,/尚有数据/);
 await v.click(button(v,'继续导入下一批'));assert.equal(added.length,2);assert.equal(closed,1);
 assert.deepEqual(calls.filter(r=>r.path.endsWith('import')).map(r=>r.body.feature_offset),[0,10000]);
});
test('CSV exact category filter is explicit in the import request',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const saved=globalThis.FileReader;t.after(()=>globalThis.FileReader=saved);
 globalThis.FileReader=class{readAsDataURL(){this.result='data:text/csv;base64,AAAA';this.onload();}abort(){this.onabort?.();}};
 const calls=[];globalThis.fetch=async(url,options)=>{const req=JSON.parse(options.body);calls.push(req);return reply(req.path.endsWith('inspect')?{kind:'csv',driver:'CSV',crs:null,fields:['x','y','中类'],preview:[],row_count:63404,suggested_x:'x',suggested_y:'y'}:{resource:{kind:'dataset',id:'supermarkets'}});};
 await v.render(React.createElement(Import,{file:{name:'shopping.csv',size:18487670},onClose(){},async onImported(){}}));
 await v.click(button(v,'WGS84'));await choose(v,'CSV 属性筛选字段','中类');assert.ok(button(v,'添加到工程').disabled);
 const textarea=input(v,'CSV 属性筛选值');Object.getOwnPropertyDescriptor(v.window.HTMLTextAreaElement.prototype,'value').set.call(textarea,'超级市场');await v.event(textarea,new v.window.Event('input',{bubbles:true}));
 await v.click(button(v,'添加到工程'));assert.equal(calls.at(-1).body.csv.filter_field,'中类');assert.deepEqual(calls.at(-1).body.csv.filter_values,['超级市场']);
});
