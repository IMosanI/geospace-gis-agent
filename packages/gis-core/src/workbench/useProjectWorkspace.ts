import {useCallback,useEffect,useRef,useState} from 'react';
import {api} from './api.ts';
import type {Project,Content,Task,Layer} from './api.ts';
import {loadLayerContents} from './layerResources.mjs';

export function useProjectWorkspace(onError:(error:unknown)=>void) {
  const [project,setProject]=useState<Project|null>(null),[contents,setContents]=useState<Record<string,Content>>({});
  const [tasks,setTasks]=useState<Task[]>([]),[selected,setSelected]=useState(''),[fit,setFit]=useState<string|null>(null);
  const [unavailable,setUnavailable]=useState<Record<string,any>>({});
  const current=useRef<Project|null>(null),cache=useRef<Record<string,Content>>({}),versions=useRef<Record<string,string>>({});
  const loadToken=useRef(0),requested=useRef(''),pending=useRef(new Map<string,{token:number;promise:Promise<void>}>());
  const controllers=useRef(new Set<AbortController>()),alive=useRef(true),failure=useRef(onError);failure.current=onError;
  const invalidate=useCallback(()=>{loadToken.current++;controllers.current.forEach(c=>c.abort());controllers.current.clear();},[]);
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;invalidate();};},[invalidate]);
  const beginProject=useCallback((id:string)=>{
    invalidate();requested.current=id;current.current=null;cache.current={};versions.current={};
    setProject(null);setContents({});setTasks([]);setSelected('');setFit(null);setUnavailable({});
  },[invalidate]);
  const refresh=useCallback(async function refreshProject(id:string, afterPending=false){
    if(requested.current!==id||!alive.current)return;
    const token=loadToken.current,existing=pending.current.get(id);
    if(existing?.token===token){
      await existing.promise;
      if(afterPending&&token===loadToken.current)await refreshProject(id);
      return;
    }
    const controller=new AbortController();controllers.current.add(controller);
    const valid=()=>alive.current&&!controller.signal.aborted&&token===loadToken.current&&requested.current===id;
    const operation=(async()=>{
      try{
        const p:Project=await api('GET','/v1/projects/'+id,undefined,controller.signal);
        if(!valid()||(current.current?.id===id&&current.current.revision>p.revision))return;
        let status:any={layers:[]};
        try{status=await api('GET','/v1/projects/'+id+'/resource-status',undefined,controller.signal);}catch(e:any){if(e.status!==404)throw e;}
        if(!valid()||(status.project_revision&&status.project_revision!==p.revision))return;
        const loaded:{contents:Record<string,Content>;keys:Record<string,string>;unavailable:Record<string,unknown>}=await loadLayerContents(p,status.layers||[],cache.current,versions.current,(layer:Layer)=>api('GET','/v1/projects/'+id+'/layers/'+layer.id+'/content',undefined,controller.signal));
        const t=await api('GET','/v1/projects/'+id+'/tasks',undefined,controller.signal);
        if(!valid()||(current.current?.id===id&&current.current.revision>p.revision))return;
        current.current=p;setProject(old=>old?.id===p.id&&old.revision===p.revision?old:p);
        const changed=Object.keys(loaded.contents).length!==Object.keys(cache.current).length||Object.keys(loaded.contents).some(k=>loaded.contents[k]!==cache.current[k]);
        cache.current=loaded.contents;versions.current=loaded.keys;if(changed)setContents(loaded.contents);
        setUnavailable(old=>JSON.stringify(old)===JSON.stringify(loaded.unavailable)?old:loaded.unavailable);
        setTasks(old=>JSON.stringify(old)===JSON.stringify(t.tasks)?old:t.tasks);
        setSelected(old=>p.layers.some(layer=>layer.id===old)?old:p.layers[0]?.id||'');
        localStorage.setItem('geospace-project',p.id);
      }catch(error){if(valid())failure.current(error);}
    })();
    pending.current.set(id,{token,promise:operation});
    try{await operation;}finally{controllers.current.delete(controller);if(pending.current.get(id)?.promise===operation)pending.current.delete(id);}
  },[]);
  return {project,setProject,contents,tasks,selected,setSelected,fit,setFit,unavailable,current,cache,versions,requested,refresh,beginProject,invalidate};
}
