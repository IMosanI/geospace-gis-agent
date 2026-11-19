import {useDockedPanel} from './WorkspaceViews.tsx';
import React,{useEffect,useState} from 'react';
import {api} from './api.ts';

export function TaskDiagnostics({projectId,taskId,onClose}:{projectId:string;taskId:string;onClose:()=>void}){
 const docked=useDockedPanel();
  const [attempts,setAttempts]=useState<Array<{attempt:number;log:string}>|null>(null),[error,setError]=useState('');
  useEffect(()=>{
    const controller=new AbortController();setAttempts(null);setError('');
    void api('GET',`/v1/projects/${projectId}/tasks/${taskId}/diagnostics`,undefined,controller.signal).then(value=>{if(!controller.signal.aborted)setAttempts(value.attempts);}).catch(error=>{if(!controller.signal.aborted)setError(error.message);});
    return()=>controller.abort();
  },[projectId,taskId]);
  return <section className="gs-tool" role={docked?'region':'dialog'} data-workspace-panel={docked||undefined} aria-label="任务诊断"><header><strong>任务诊断</strong>{!docked&&<button onClick={onClose}>关闭</button>}</header>{error?<p role="alert">{error}</p>:attempts===null?<p>正在读取诊断…</p>:attempts.length===0?<p>此任务暂无已完成的诊断记录。</p>:attempts.map(value=><details key={value.attempt} open><summary>第 {value.attempt} 次执行</summary><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere',maxHeight:320,overflow:'auto'}}>{value.log}</pre></details>)}</section>;
}
