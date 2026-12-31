import test from 'node:test';import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';
const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
const tool={id:'insar.normalize',version:'1.0.0',name:'InSAR单位规范化',description:'',input_schema:{required:['source','quantity','unit','positive_direction','reference'],properties:{source:{type:'object',properties:{kind:{enum:['raster','artifact']},id:{type:'string'}}},band:{type:'integer',default:1},quantity:{type:'string',enum:['velocity','displacement']},unit:{type:'string',enum:['mm/year','m/year','mm','m']},positive_direction:{type:'string',enum:['toward','away']},reference:{type:'string'}}}};
const layer={id:'l',name:'LOS',resource:{kind:'raster',id:'r',version:'v'}},project={id:'p',layers:[layer]};
test('InSAR requires explicit quantity, units and LOS direction; oversized grids default to a confirmed service without weakening parameter checks',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());globalThis.fetch=async()=>({ok:true,json:async()=>({data:{implementations:[{id:'python',tool_id:'insar.normalize',available:true}]}})});
 const contents={l:{kind:'raster',descriptor:{count:1,width:1024,height:1024,crs:'EPSG:4326',transform:[0.01,0,114,0,-0.01,23]}}};
 await v.render(React.createElement(Dialog,{tool,project,contents,initialLayerId:'l',offset:0,onClose:()=>{},onAccepted:()=>{}}));
 const selects=[...v.container.querySelectorAll('.gs-tool-fields select')];assert.equal(selects[0].value,'python');assert.match(v.container.querySelector('[aria-label="计算位置与引擎推荐"]').textContent,/自动推荐：GIS 服务.*1024 × 1024.*262,144/);for(const select of selects.slice(2))assert.equal(select.value,'');
 assert.ok([...v.container.querySelectorAll('button')].find(b=>b.textContent==='运行分析').disabled);
 async function choose(select,value){select.value=value;await v.event(select,new v.window.Event('change',{bubbles:true}));}
 await choose(selects[2],'velocity');await choose(selects[3],'m/year');await choose(selects[4],'away');
 const reference=[...v.container.querySelectorAll('label')].find(l=>l.textContent.includes('参考基准')).querySelector('input');await v.setInput(reference,'explicit stable point');
 await choose(selects[0],'browser-raster');assert.match(v.container.textContent,/手动选择已保留/);assert.ok([...v.container.querySelectorAll('button')].find(b=>b.textContent==='运行分析').disabled);
 await v.click([...v.container.querySelectorAll('button')].find(b=>b.textContent==='恢复自动推荐'));assert.equal(selects[0].value,'python');
 assert.ok([...v.container.querySelectorAll('button')].find(b=>b.textContent==='运行分析').disabled===false);
});

test('engine follows the current grid, but never overrides a manual engine or auto-submits',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());
 const sent=[];let verify;
 globalThis.fetch=async(_,options)=>{
   const req=JSON.parse(options.body);
   if(req.method==='GET'){
     const list=await new Promise(resolve=>{verify=resolve;});
     return {ok:true,json:async()=>({data:{implementations:list}})};
   }
   sent.push(req);return {ok:true,json:async()=>({data:{id:'submitted'}})};
 };
 const other={id:'small',name:'小裁片',resource:{kind:'raster',id:'tile',version:'v2'}};
 const grid={count:1,width:512,height:512,crs:'EPSG:32650',transform:[80,0,114,0,-80,23]};
 const large={...grid,width:513};
 await v.render(React.createElement(Dialog,{tool,project:{id:'p',layers:[layer,other]},
   contents:{l:{kind:'raster',descriptor:large},small:{kind:'raster',descriptor:grid}},offset:0,onClose(){},onAccepted(){}}));
 const guidance=()=>v.container.querySelector('[aria-label="计算位置与引擎推荐"]').textContent;
 assert.match(guidance(),/正在查询执行引擎/);
 assert.doesNotMatch(guidance(),/没有已确认可执行的引擎/);
 await act(async()=>verify([{id:'python',tool_id:tool.id,available:true}]));
 const engine=v.container.querySelector('[aria-label="执行引擎"]');
 const source=[...v.container.querySelectorAll('.gs-tool-fields select')].find(select=>[...select.options].some(o=>o.value==='tile'));
 async function choose(el,id){el.value=id;await v.event(el,new v.window.Event('change',{bubbles:true}));}
 assert.equal(engine.value,'python');
 await choose(source,'tile');assert.equal(engine.value,'browser-raster');
 await choose(engine,'python');await choose(source,'r');await choose(source,'tile');
 assert.equal(engine.value,'python');assert.match(guidance(),/已指定：GIS 服务/);
 await v.click([...v.container.querySelectorAll('button')].find(b=>b.textContent==='恢复自动推荐'));
 assert.equal(engine.value,'browser-raster');
 assert.deepEqual(sent,[]);
});
