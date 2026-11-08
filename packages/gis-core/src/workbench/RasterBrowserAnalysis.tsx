import React,{useEffect,useRef,useState} from 'react';
import rasterWorkerSource from 'geospace-raster-worker';
import {executeInWorker} from '../processing/executor.mjs';
import {rasterContract} from '../processing/contract.mjs';
import {draftIdentity} from '../processing/job.mjs';
import {prepareRasterJob,createRasterSnapshotLoader,downloadRasterResult,toBase64} from '../processing/raster-job.mjs';
import {api,type Tool,type Project,type Content} from './api';
const loadSnapshot=createRasterSnapshotLoader((id,payload,signal)=>api('POST','/v1/projects/'+id+'/browser-raster-input',payload,signal,30000));
export function RasterBrowserAnalysis({tool,input,project,contents,name,validation,onBusy,onAccepted}:{tool:Tool;input:Record<string,any>;project:Project;contents:Record<string,Content>;name:string;validation:string;onBusy:(busy:boolean)=>void;onAccepted:()=>void}){
  const [phase,setPhase]=useState('idle'),[error,setError]=useState(''),[completed,setCompleted]=useState<any>(null);
  const operation=useRef<AbortController|null>(null),identity=draftIdentity(tool,input,project,name);
  useEffect(()=>{setCompleted(null);setError('');setPhase('idle');onBusy(false);return()=>{operation.current?.abort();operation.current=null;};},[identity]);
  useEffect(()=>()=>onBusy(false),[]);
  async function calculate(){
    if(validation||!name.trim()||operation.current)return;
    const abort=new AbortController();operation.current=abort;onBusy(true);setCompleted(null);setError('');setPhase('loading');
    try{
      const job=prepareRasterJob(tool,input,project,contents,name,crypto.randomUUID());
      const snapshot=await loadSnapshot(job,abort.signal);if(operation.current!==abort||abort.signal.aborted)return;
      setPhase('calculating');const result=await executeInWorker(rasterWorkerSource,snapshot,{signal:abort.signal,timeoutMs:rasterContract.limits.timeout_ms});
      if(operation.current!==abort||abort.signal.aborted)return;setCompleted({...job,result});setPhase('computed');
    }catch(e:any){if(operation.current===abort){setError(e.name==='AbortError'?'计算已取消，工程未新增成果。':e.message);setPhase('idle');}}
    finally{if(operation.current===abort){operation.current=null;onBusy(false);}}
  }
  async function save(){
    if(!completed||operation.current)return;
    const abort=new AbortController();operation.current=abort;onBusy(true);setError('');setPhase('saving');
    try{
      await api('POST','/v1/projects/'+completed.project_id+'/browser-raster-results',{...completed.publication,tiff_base64:toBase64(completed.result.tiff),metadata:completed.result.metadata},abort.signal,30000);
      if(operation.current!==abort||abort.signal.aborted)return;setPhase('saved');onAccepted();
    }catch(e:any){if(operation.current===abort&&!abort.signal.aborted){setError(e.message+'；GeoTIFF结果仍可下载。');setPhase('computed');}}
    finally{if(operation.current===abort){operation.current=null;onBusy(false);}}
  }
  const working=['loading','calculating'].includes(phase),s=completed?.result.statistics;
  return <div className="gs-browser-analysis"><p className="gs-muted">读取真实波段与有效像元掩膜，按完整分辨率在浏览器计算。最多262,144像元；首次加载及保存需要GIS服务，已加载的同版本输入可复用。无需QGIS。</p>
    {tool.id==='raster.index'?<p className="gs-muted">按所选谱段计算 (A−B)/(A+B)，源标定只应用一次；请核对波段角色。</p>:<p className="gs-muted">仅规范相对视线向（LOS）形变的单位与正值方向，不推断垂直沉降。</p>}
    {completed&&<div className="gs-browser-result" role="status"><strong>{phase==='saved'?'已保存到工程':'计算完成 · 尚未保存'}</strong><span>{completed.result.width} × {completed.result.height} · {s.valid_count} 个有效像元</span><small>{completed.result.grid.crs} · Float32 GeoTIFF · 保留原网格</small><small>数值范围：{s.minimum===null?'无有效像元':s.minimum.toPrecision(6)+' 至 '+s.maximum.toPrecision(6)}{completed.result.metadata.output_unit?' '+completed.result.metadata.output_unit:''}</small><div><button onClick={()=>downloadRasterResult(completed.result,name)}>下载 GeoTIFF</button><button className="gs-primary" onClick={save} disabled={phase==='saving'||phase==='saved'}>{phase==='saving'?'正在保存…':phase==='saved'?'已保存':'保存到工程'}</button></div></div>}
    {error&&<p className="gs-error" role="alert">{error}</p>}
    <footer><span>{phase==='loading'?'正在加载完整分辨率像元…':phase==='calculating'?'浏览器正在计算并编码GeoTIFF…':phase==='saving'?'正在核对网格并保存…':'先计算并查看数值，再保存到工程'}</span>{working?<button onClick={()=>operation.current?.abort()}>取消计算</button>:<button className="gs-primary" onClick={calculate} disabled={Boolean(validation)||!name.trim()||phase==='saving'}>{completed?'重新计算':'运行分析'}</button>}</footer>
  </div>;
}
