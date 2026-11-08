import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
import {executeWasmInWorker} from '../src/processing/wasm-executor.mjs';
const stub={name:'wasm-ui-workers',setup(b){b.onResolve({filter:/^geospace-(browser|wasm)-worker$/},args=>({path:args.path,namespace:'stub-worker'}));b.onLoad({filter:/.*/,namespace:'stub-worker'},()=>({contents:'export default "test worker"',loader:'js'}));}};
const BrowserAnalysis=await compileComponent(new URL('../src/workbench/BrowserAnalysis.tsx',import.meta.url),'BrowserAnalysis',[stub]);
test('WASM download cancellation releases busy state and load failure can be retried without publication',async t=>{
  const view=await domHarness();t.after(()=>view.cleanup());let signal,calls=0;
  globalThis.fetch=async(_url,options)=>{calls++;signal=options.signal;return calls===1?new Promise((_,reject)=>signal.addEventListener('abort',()=>reject(signal.reason),{once:true})):new Response('unavailable',{status:503});};
  const props={tool:{id:'vector.explode',version:'1.0.0'},input:{source:{kind:'dataset',id:'d'}},project:{id:'p',layers:[{id:'l',resource:{kind:'dataset',id:'d',version:'v'}}]},contents:{l:{kind:'vector',descriptor:{feature_count:1},geojson:{type:'FeatureCollection',features:[{type:'Feature',properties:null,geometry:{type:'Point',coordinates:[1,1]}}]}}},name:'拆分结果',validation:'',onBusy:()=>{},onAccepted:()=>assert.fail('must not publish')};
  await view.render(React.createElement(BrowserAnalysis,props));
  const button=text=>[...view.container.querySelectorAll('button')].find(b=>b.textContent===text);
  await view.click(button('运行分析'));assert.match(view.container.textContent,/正在加载/);
  await view.click(button('取消计算'));assert.equal(signal.aborted,true);assert.match(view.container.textContent,/计算已取消/);
  await view.click(button('运行分析'));assert.equal(calls,2);assert.match(view.container.textContent,/加载失败/);assert.equal(button('保存到工程'),undefined);assert.equal(button('运行分析').disabled,false);
});
test('only one WASM heap can run at a time, and cancelling releases the slot for retry',async()=>{
  const workers=[];class Worker{constructor(){workers.push(this);}postMessage(){}terminate(){this.terminated=true;}}
  const urlApi={createObjectURL:()=> 'blob:test',revokeObjectURL:()=>{}};
  const abort=new AbortController();const first=executeWasmInWorker('source',{}, {signal:abort.signal,WorkerCtor:Worker,urlApi});
  const rejection=assert.rejects(first,{name:'AbortError'});
  await assert.rejects(executeWasmInWorker('source',{}, {WorkerCtor:Worker,urlApi}),/另一项/);
  abort.abort();await rejection;assert.equal(workers[0].terminated,true);
  const next=executeWasmInWorker('source',{}, {WorkerCtor:Worker,urlApi});
  workers[1].onmessage({data:{result:{type:'FeatureCollection',features:[]}}});
  assert.equal((await next).features.length,0);assert.equal(workers[1].terminated,true);
});
