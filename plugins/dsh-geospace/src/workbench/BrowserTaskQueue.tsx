import React,{useEffect,useRef,useState} from 'react';
import vectorWorker from 'geospace-browser-worker';
import wasmWorker from 'geospace-wasm-worker';
import rasterWorker from 'geospace-raster-worker';
import {browserContracts} from '../processing/contract.mjs';
import {loadWasmAsset} from '../processing/asset.mjs';
import {executeInWorker} from '../processing/executor.mjs';
import {executeWasmInWorker} from '../processing/wasm-executor.mjs';
import {toBase64} from '../processing/raster-job.mjs';
import {runBrowserTask} from '../processing/task-runner.mjs';
import {api,type Project,type Task} from './api';
const labels:any={claiming:'准备执行',loading:'读取输入',calculating:'浏览器计算中',saving:'保存成果',succeeded:'完成'};
async function compute(job:any,signal:AbortSignal){
 const engine=browserContracts.find(c=>c.id===job.engine_id&&c.version===job.engine_version&&c.tools[job.computation.tool_id]===job.computation.tool_version);
 if(!engine)throw new Error('插件版本与任务引擎不匹配，请更新后重试');
 if(engine.kind==='raster'){const r=await executeInWorker(rasterWorker,job.computation,{signal,timeoutMs:engine.limits.timeout_ms});return {tiff_base64:toBase64(r.tiff),metadata:r.metadata};}
 if(engine.id==='browser-geolibre'){const wasmBytes=await loadWasmAsset(signal);return {geojson:await executeWasmInWorker(wasmWorker,{job:job.computation,wasmBytes},{signal,timeoutMs:engine.limits.timeout_ms})};}
 return {geojson:await executeInWorker(vectorWorker,job.computation,{signal,timeoutMs:engine.limits.timeout_ms})};
}
export function BrowserTaskQueue({project,tasks,authorizedRuns,onChanged}:{project:Project;tasks:Task[];authorizedRuns:Set<string>;onChanged:()=>void}){
 const [busy,setBusy]=useState(''),[phase,setPhase]=useState(''),[error,setError]=useState(''),[approved,setApproved]=useState<Set<string>>(()=>new Set());
 const operation=useRef<AbortController|null>(null),alive=useRef(true),attempted=useRef(new Set<string>()),latest=useRef(tasks);latest.current=tasks;
 const pending=tasks.filter(t=>t.execution?.location==='browser'&&['queued','running','cancelling'].includes(t.status));
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;operation.current?.abort(new DOMException('工作台已关闭','AbortError'));};},[]);
 async function start(task:Task){
  if(operation.current)return;const abort=new AbortController();operation.current=abort;attempted.current.add(task.id);setBusy(task.id);setError('');
  try{await runBrowserTask({projectId:project.id,taskId:task.id,api,compute,signal:abort.signal,onPhase:p=>{if(alive.current)setPhase(p);}});}
  catch(e:any){if(alive.current)setError(e.message||'浏览器执行失败');}
  finally{if(operation.current===abort){operation.current=null;if(alive.current){setBusy('');setPhase('');onChanged();}}}
 }
 useEffect(()=>{
  if(operation.current)return;
  const next=pending.find(t=>t.status==='queued'&&t.model_run_id&&(authorizedRuns.has(t.model_run_id)||approved.has(t.model_run_id))&&!attempted.current.has(t.id));
  if(next)void start(next);
 },[tasks,authorizedRuns,approved,busy]);
 async function action(task:Task,kind:string){
  try{if(kind==='cancel')operation.current&&busy===task.id&&operation.current.abort(new DOMException('任务已取消','AbortError'));await api('POST','/v1/projects/'+project.id+'/tasks/'+task.id+(kind==='cancel'?'/cancel':'/browser/fallback'),kind==='cancel'?undefined:{});setError('');onChanged();}
  catch(e:any){setError(e.message);}
 }
 if(!pending.length&&!error)return null;
 return <details className="gs-browser-task-queue"><summary>{busy?'浏览器任务 · '+(labels[phase]||phase):'浏览器待执行任务 ('+pending.length+')'}</summary>{error&&<p className="gs-error" role="alert">{error}</p>}{pending.map(task=><article key={task.id}><strong>{task.request.output_name||task.request.tool_id}</strong><span>{busy===task.id?(labels[phase]||phase):task.status==='queued'?'等待工作台执行':task.status==='cancelling'?'正在取消':'其他工作台执行中'}</span><small>{Object.values(task.execution.sources).map((b:any)=>project.layers.find(l=>l.id===b.layer_id)?.name||'模型中间成果').join('、')}{task.request.input?.distance?' · '+task.request.input.distance+' '+(task.request.input.unit||''):''}{task.request.input?.index?' · '+task.request.input.index+' · 波段 '+task.request.input.band_a+' / '+task.request.input.band_b:''}{task.request.input?.quantity?' · '+(task.request.input.quantity==='velocity'?'形变速率':'累计形变')+' · '+task.request.input.unit+' · '+(task.request.input.positive_direction==='away'?'远离传感器为正':'朝向传感器为正')+' · 参考：'+task.request.input.reference:''}</small><div>{task.status==='queued'&&<><button disabled={Boolean(busy)} onClick={()=>void start(task)}>在浏览器执行</button>{task.model_run_id&&<button disabled={Boolean(busy)} onClick={()=>setApproved(old=>new Set([...old,task.model_run_id!]))}>执行此模型的浏览器步骤</button>}<button disabled={busy===task.id} onClick={()=>void action(task,'fallback')}>改用 GIS 服务</button></>}<button onClick={()=>void action(task,'cancel')}>取消任务</button></div></article>)}<p className="gs-muted">工作台关闭后保留未完成任务；重新打开可继续执行或改用 GIS 服务。</p></details>;
}
