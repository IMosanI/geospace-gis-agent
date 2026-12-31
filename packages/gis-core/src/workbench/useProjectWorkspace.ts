import {useCallback,useEffect,useRef,useState} from 'react';
import {api} from './api.ts';
import type {Project,Content,Task,Layer} from './api.ts';
import {loadLayerContents} from './layerResources.mjs';

export function useProjectWorkspace(onError:(error:unknown)=>void) {
  const [project,setProjectState]=useState<Project|null>(null),[contents,setContents]=useState<Record<string,Content>>({});
  const [nextOffset,setNextOffset]=useState<number|null>(null);
  const pageHead=useRef<string|undefined>(undefined);
  const [tasks,setTasks]=useState<Task[]>([]),[selected,setSelected]=useState(''),[fit,setFit]=useState<string|null>(null);
  const [unavailable,setUnavailable]=useState<Record<string,any>>({});
  const current=useRef<Project|null>(null),cache=useRef<Record<string,Content>>({}),versions=useRef<Record<string,string>>({});
  const loadToken=useRef(0),requested=useRef(''),pending=useRef(new Map<string,{token:number;promise:Promise<void>}>());
  const controllers=useRef(new Set<AbortController>()),alive=useRef(true),failure=useRef(onError);failure.current=onError;
  // Project replies contain fresh layer objects even when a pan changed only the view.
  // Preserve layer identity for map rendering, selection and any open edit interaction.
  const setProject=useCallback((next:Project|null)=>{
    setProjectState(previous=>{
      if(!previous||!next||previous.id!==next.id)return next;
      if(previous.revision===next.revision)return previous;
      if(JSON.stringify(previous.layers)===JSON.stringify(next.layers))return {...next,layers:previous.layers};
      return next;
    });
  },[]);
  const invalidate=useCallback(()=>{loadToken.current++;controllers.current.forEach(c=>c.abort());controllers.current.clear();},[]);
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;invalidate();};},[invalidate]);
  const beginProject=useCallback((id:string)=>{
    invalidate();requested.current=id;current.current=null;cache.current={};versions.current={};
    setProject(null);setContents({});setTasks([]);setNextOffset(null);pageHead.current=undefined;setSelected('');setFit(null);setUnavailable({});
  },[invalidate,setProject]);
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
        const base=current.current;
        let p:Project;
        if(base?.id===id){
          try{
            const {changed,project:full,...patch}=await api('GET','/v1/projects/'+id+'/sync/'+base.revision,undefined,controller.signal);
            p=full??(base.revision===patch.revision?base:{...base,...patch});
          }catch(e:any){
            if(e.status!==404&&e.status!==409)throw e;
            p=await api('GET','/v1/projects/'+id,undefined,controller.signal);
          }
        }else p=await api('GET','/v1/projects/'+id,undefined,controller.signal);
        if(!valid()||(current.current?.id===id&&current.current.revision>p.revision))return;
        let status:any={layers:[]};
        try{status=await api('GET','/v1/projects/'+id+'/resource-status',undefined,controller.signal);}catch(e:any){if(e.status!==404)throw e;}
        if(!valid()||(status.project_revision&&status.project_revision!==p.revision))return;
        const loaded:{contents:Record<string,Content>;keys:Record<string,string>;unavailable:Record<string,unknown>}=await loadLayerContents(p,status.layers||[],cache.current,versions.current,(layer:Layer)=>api('GET','/v1/projects/'+id+'/layers/'+layer.id+'/content',undefined,controller.signal));
        const t=await api('GET','/v1/projects/'+id+'/tasks',undefined,controller.signal);
        if(!valid()||(current.current?.id===id&&current.current.revision>p.revision))return;
        current.current=p;setProject(p);
        const changed=Object.keys(loaded.contents).length!==Object.keys(cache.current).length||Object.keys(loaded.contents).some(k=>loaded.contents[k]!==cache.current[k]);
        cache.current=loaded.contents;versions.current=loaded.keys;if(changed)setContents(loaded.contents);
        setUnavailable(old=>JSON.stringify(old)===JSON.stringify(loaded.unavailable)?old:loaded.unavailable);
        if(pageHead.current!==t.tasks[0]?.id){
          pageHead.current=t.tasks[0]?.id;
          setNextOffset((t as any).next_offset??null);
        }
        setTasks(old=>{
          const page=[...t.tasks];
          if(old.length>100&&page[0]?.id===old[0]?.id)page.push(...old.slice(100));
          return JSON.stringify(old)===JSON.stringify(page)?old:page;
        });
        setSelected(old=>p.layers.some(layer=>layer.id===old)?old:p.layers[0]?.id||'');
        localStorage.setItem('geospace-project',p.id);
      }catch(error){if(valid())failure.current(error);}
    })();
    pending.current.set(id,{token,promise:operation});
    try{await operation;}finally{controllers.current.delete(controller);if(pending.current.get(id)?.promise===operation)pending.current.delete(id);}
  },[setProject]);
  async function moreTasks(){
    const id=current.current?.id,token=loadToken.current;
    if(!id||nextOffset===null)return;
    const reply=await api('GET','/v1/projects/'+id+'/tasks?offset='+tasks.length);
    if(token!==loadToken.current||requested.current!==id||tasks[0]?.id!==pageHead.current)return;
    setTasks(old=>[...old,...reply.tasks.filter((t:Task)=>!old.some(row=>row.id===t.id))]);
    setNextOffset(reply.next_offset??null);
  }
  return {project,setProject,contents,tasks,moreTasks,hasMore:nextOffset!==null,selected,setSelected,fit,setFit,unavailable,current,cache,versions,requested,refresh,beginProject,invalidate};
}
