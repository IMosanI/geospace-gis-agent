import test from 'node:test';import assert from 'node:assert/strict';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
import {validateQgisForm} from '../src/workbench/qgisForm.mjs';
const Dialog=await compileComponent(new URL('../src/workbench/QgisRunDialog.tsx',import.meta.url),'QgisRunDialog');
const project={id:'project',layers:['A','B'].map(id=>({id,name:id,resource:{kind:'raster',id:'r'+id,version:'v'}}))};
const contents={A:{kind:'raster',descriptor:{count:1,crs:'EPSG:32649',bounds:[1,2,3,4]}},B:{kind:'raster',descriptor:{count:1,width:78,height:68,crs:'EPSG:32650',bounds:[114.6,25.6,115.1,26],transform:[500,0,269000,0,-500,2870500]}}};
const contract={supported:true,outputs:{OUTPUT:{kind:'raster',label:'Aligned'}},parameters:{
 INPUT:{kind:'resource',resource_kind:'raster',label:'Input',optional:false},REFERENCE_LAYER:{kind:'resource',resource_kind:'raster',label:'Reference',optional:false},
 EXTENT:{kind:'extent',label:'Extent',optional:true},CRS:{kind:'crs',label:'CRS',optional:true}}};
test('QGIS alignment form submits target bounds and preserves differing raster CRS inputs',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[];
 globalThis.fetch=async(url,options)=>{const call=JSON.parse(options.body);calls.push(call);return {ok:true,json:async()=>({data:call.method==='GET'?{algorithm_details:{name:'Align raster'},geospace_execution:contract}:{status:'queued'}})};};
 await v.render(React.createElement(Dialog,{algorithmId:'native:alignsingleraster',project,contents,onClose:()=>{},onAccepted:()=>{}}));
 const reference=[...v.container.querySelectorAll('label')].find(l=>l.textContent.includes('参考栅格')).querySelector('select');reference.value='B';await v.event(reference,new v.window.Event('change',{bubbles:true}));
 assert.match(v.container.textContent,/保留各输入的真实坐标系/);
 const enabled=v.container.querySelector('[aria-label="指定QGIS目标范围"]');await v.click(enabled);
 assert.equal(v.container.querySelector('[aria-label="QGIS目标范围西"]').value,'269000');
 assert.equal(v.container.querySelector('[aria-label="QGIS目标范围北"]').value,'2870500');
 const run=[...v.container.querySelectorAll('button')].find(b=>b.textContent==='运行算法');assert.equal(run.disabled,false);await v.click(run);
 const input=calls.at(-1).body.input;assert.deepEqual(input.parameters.EXTENT,[269000,2836500,308000,2870500]);assert.equal(input.rasters.length,2);assert.deepEqual(input.bindings,{INPUT:'raster:0',REFERENCE_LAYER:'raster:1'});
 const crs=[...v.container.querySelectorAll('label')].find(l=>l.textContent.startsWith('结果坐标系')).querySelector('input');await v.setInput(crs,'EPSG:32648');
 assert.equal(v.container.querySelector('[aria-label="指定QGIS目标范围"]').checked,false);
});
test('QGIS target extent validation rejects paths, incomplete values and reversed coordinates',()=>{
 for(const EXTENT of ['/private/path',[0,0,1],[1,0,0,1],[0,0,NaN,1],[false,0,1,1]])assert.match(validateQgisForm(contract,{INPUT:'A',REFERENCE_LAYER:'B'},{EXTENT},'OUTPUT','',project,contents),/目标坐标系/);
 assert.equal(validateQgisForm(contract,{INPUT:'A',REFERENCE_LAYER:'B'},{EXTENT:[0,0,10,10]},'OUTPUT','',project,contents),'');
});
