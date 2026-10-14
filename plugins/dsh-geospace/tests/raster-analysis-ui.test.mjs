import test from 'node:test';import assert from 'node:assert/strict';import {readFileSync} from 'node:fs';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';
import {executeRaster} from '../src/processing/raster.mjs';import {encodeRasterTiff} from '../src/processing/raster-tiff.mjs';
const Component=await compileComponent(new URL('../src/workbench/RasterBrowserAnalysis.tsx',import.meta.url),'RasterBrowserAnalysis');
const snapshot=JSON.parse(readFileSync(new URL('./fixtures/browser-raster-golden.json',import.meta.url))).cases[0].snapshot;
async function environment(t,paused=false){
 const view=await domHarness(),saved={Worker:globalThis.Worker,create:URL.createObjectURL,revoke:URL.revokeObjectURL},workers=[],calls=[],accepted=[],busy=[];
 const s=structuredClone(snapshot);s.source.resource.id=crypto.randomUUID();s.input.source.id=s.source.resource.id;
 let failSave=true;
 globalThis.fetch=async(_url,options)=>{const call=JSON.parse(options.body);calls.push(call);if(call.path.endsWith('input'))return {ok:true,json:async()=>({data:s})};if(failSave)throw Error('offline');return {ok:true,json:async()=>({data:{status:'succeeded'}})};};
 class Worker{constructor(){workers.push(this);}postMessage(payload){this.payload=payload;if(!paused)this.onmessage({data:{result:this.result()}});}result(){const r=executeRaster(this.payload);r.tiff=encodeRasterTiff(r);return r;}terminate(){this.terminated=true;}}
 globalThis.Worker=Worker;URL.createObjectURL=()=> 'blob:test';URL.revokeObjectURL=()=>{};
 t.after(async()=>{await view.cleanup();globalThis.Worker=saved.Worker;URL.createObjectURL=saved.create;URL.revokeObjectURL=saved.revoke;});
 const props={tool:{id:s.tool_id,version:s.tool_version},input:s.input,project:{id:'project',layers:[{id:s.source.layer_id,resource:s.source.resource}]},contents:{[s.source.layer_id]:{kind:'raster',descriptor:{...s.grid,count:2}}},name:'指数',validation:'',onAccepted:()=>accepted.push(true),onBusy:v=>busy.push(v)};
 await view.render(React.createElement(Component,props));return {view,props,workers,calls,accepted,busy,online:()=>failSave=false,button:text=>[...view.container.querySelectorAll('button')].find(b=>b.textContent===text)};
}
test('real pixel input goes to raster worker; TIFF survives failed save and retry has one receipt key',async t=>{
 const e=await environment(t);await e.view.click(e.button('运行分析'));assert.match(e.view.container.textContent,/4 个有效像元/);assert.equal(e.calls.length,1);assert.equal(e.calls[0].path,'/v1/projects/project/browser-raster-input');assert.ok(e.workers[0].terminated);
 await e.view.click(e.button('保存到工程'));assert.match(e.view.container.textContent,/仍可下载/);const key=e.calls[1].body.request.request_key;assert.ok(['4d4d002a','49492a00'].includes(Buffer.from(e.calls[1].body.tiff_base64,'base64').subarray(0,4).toString('hex')));assert.ok(e.button('下载 GeoTIFF'));
 e.online();await e.view.click(e.button('保存到工程'));assert.equal(e.calls[2].body.request.request_key,key);assert.equal(e.accepted.length,1);assert.ok(e.button('已保存').disabled);
 await e.view.render(React.createElement(Component,{...e.props,project:{...e.props.project,layers:[...e.props.project.layers,{id:'unrelated',resource:{kind:'artifact',id:'new',version:'v'}}]}}));assert.ok(e.button('已保存'));
 await e.view.click(e.button('重新计算'));assert.equal(e.calls.length,3);assert.equal(e.workers.length,2);
});
test('cancel and source changes terminate CPU work and discard late messages',async t=>{
 const e=await environment(t,true);await e.view.click(e.button('运行分析'));await e.view.click(e.button('取消计算'));assert.ok(e.workers[0].terminated);assert.match(e.view.container.textContent,/取消/);
 await e.view.click(e.button('运行分析'));const w=e.workers[1];await e.view.render(React.createElement(Component,{...e.props,project:{...e.props.project,id:'other'}}));assert.ok(w.terminated);
 await act(async()=>w.onmessage({data:{result:w.result()}}));assert.equal(e.button('保存到工程'),undefined);assert.equal(e.accepted.length,0);
});
