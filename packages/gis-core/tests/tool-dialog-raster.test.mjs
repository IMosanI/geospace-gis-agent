import test from 'node:test';import assert from 'node:assert/strict';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
const Dialog=await compileComponent(new URL('../src/workbench/ToolDialog.tsx',import.meta.url),'ToolDialog');
const tool={id:'insar.normalize',version:'1.0.0',name:'InSAR单位规范化',description:'',input_schema:{required:['source','quantity','unit','positive_direction','reference'],properties:{source:{type:'object',properties:{kind:{enum:['raster','artifact']},id:{type:'string'}}},band:{type:'integer',default:1},quantity:{type:'string',enum:['velocity','displacement']},unit:{type:'string',enum:['mm/year','m/year','mm','m']},positive_direction:{type:'string',enum:['toward','away']},reference:{type:'string'}}}};
const layer={id:'l',name:'LOS',resource:{kind:'raster',id:'r',version:'v'}},project={id:'p',layers:[layer]};
test('InSAR requires explicit quantity, units and LOS direction; oversized browser grids allow service fallback',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());globalThis.fetch=async()=>({ok:true,json:async()=>({data:{implementations:[{id:'python',tool_id:'insar.normalize',available:true}]}})});
 const contents={l:{kind:'raster',descriptor:{count:1,width:1024,height:1024,crs:'EPSG:4326',transform:[0.01,0,114,0,-0.01,23]}}};
 await v.render(React.createElement(Dialog,{tool,project,contents,initialLayerId:'l',offset:0,onClose:()=>{},onAccepted:()=>{}}));
 const selects=[...v.container.querySelectorAll('.gs-tool-fields select')];assert.equal(selects[0].value,'browser-raster');for(const select of selects.slice(2))assert.equal(select.value,'');
 assert.ok([...v.container.querySelectorAll('button')].find(b=>b.textContent==='运行分析').disabled);
 async function choose(select,value){select.value=value;await v.event(select,new v.window.Event('change',{bubbles:true}));}
 await choose(selects[2],'velocity');await choose(selects[3],'m/year');await choose(selects[4],'away');
 const reference=[...v.container.querySelectorAll('label')].find(l=>l.textContent.includes('参考基准')).querySelector('input');await v.setInput(reference,'explicit stable point');
 assert.match(v.container.textContent,/先裁剪/);await v.click([...v.container.querySelectorAll('button')].find(b=>b.textContent==='改用 GIS 服务计算'));assert.equal(selects[0].value,'python');assert.doesNotMatch(v.container.textContent,/请先裁剪或选择 GIS 服务/);
 assert.ok([...v.container.querySelectorAll('button')].find(b=>b.textContent==='运行分析').disabled===false);
});
