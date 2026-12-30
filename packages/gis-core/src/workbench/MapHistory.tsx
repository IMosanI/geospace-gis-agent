import React,{useEffect,useRef,useState} from 'react';
import {api,type Project} from './api.ts';
import {WorkbenchMenu} from './WorkbenchMenu.tsx';

export type Flags=Record<string,{locked?:boolean;favorite?:boolean;scale?:[number,number]}>;
type State={revision:number;flags:Flags;saved:Record<string,string>;history:{step:number;action:string;origin:string;time:string}[];redo:number};
type Command=Record<string,unknown>;
type Options={project:Project|null;current:React.MutableRefObject<Project|null>;blocked:boolean;
 flush:()=>Promise<void>;refresh:(id:string,again:boolean)=>Promise<void>;reset:()=>void;failure:(e:unknown)=>void};
export function useMapHistory(options:Options){
 const {project,current}=options,id=project?.id;
 const latest=useRef(options);latest.current=options;
 const [record,setRecord]=useState<{id:string;data:State}>();
 const [busy,setBusy]=useState(false),running=useRef(false);
 const [epoch,resetEpoch]=useState(0);
 const state=record?.id===id?record?.data:undefined;
 useEffect(()=>{
   if(!id)return;
   let done=false,reading=false;
   async function sync(){
     if(done||reading||running.current||document.hidden)return;
     reading=true;
     try{
       const data:State=await api('GET','/v1/projects/'+id+'/map-state');
       const p=current.current;
       if(!Array.isArray(data?.history)||!data.flags||!data.saved||done||!p||p.id!==id||data.revision<p.revision||running.current)return;
       if(data.revision>p.revision){
         if(latest.current.blocked)return;
         await latest.current.refresh(id!,true);
         if(current.current?.id!==id||current.current.revision!==data.revision)return;
         latest.current.reset();resetEpoch(v=>v+1);
       }
       setRecord(old=>old?.id===id&&old.data.revision===data.revision?old:{id:id!,data});
     }catch{/* Older hosts can still use the standard project API. */}
     finally{reading=false;}
   }
   void sync();
   const timer=setInterval(sync,3000);
   return ()=>{done=true;clearInterval(timer);};
 },[id,project?.revision]);
 async function run(command:Command){
   if(!id||running.current||options.blocked)return;
   running.current=true;setBusy(true);
   try{
     await options.flush();
     const p=current.current;
     if(!p||p.id!==id)return;
     const next:Project=await api('POST','/v1/projects/'+id+'/map-command',{revision:p.revision,...command});
     if(current.current?.id!==id)return;
     await options.refresh(id,true);
     if(current.current?.id!==id)return;
     if(['undo','redo','restore','replay'].includes(String(command.action))){
       options.reset();resetEpoch(v=>v+1);
     }
     const data:State=await api('GET','/v1/projects/'+id+'/map-state');
     if(current.current?.id===id&&data.revision===next.revision)setRecord({id,data});
   }catch(e){options.failure(e);await options.refresh(id,true);}
   finally{running.current=false;setBusy(false);}
 }
 return {state,epoch,run,disabled:busy||options.blocked};
}
const labels:Record<string,string>={batch:'批量方案',layer:'图层',group:'分组',layout:'图面',camera:'视角',restore:'恢复快照',replay:'回放',edit:'地图'};
export function MapHistory({tools:t}:{tools:ReturnType<typeof useMapHistory>}){
 const state=t.state;
 if(!state)return null;
 function save(action:string){
   const name=window.prompt(action==='bookmark'?'视角书签名称':'保存图层、样式和图面布局为快照')?.trim();
   if(name)void t.run({action,name});
 }
 return <WorkbenchMenu label="地图历史">
   <button disabled={t.disabled||!state.history.length} onClick={()=>t.run({action:'undo'})}>撤销地图操作</button>
   <button disabled={t.disabled||!state.redo} onClick={()=>t.run({action:'redo'})}>重做地图操作</button>
   <button disabled={t.disabled} onClick={()=>save('bookmark')}>保存视角书签</button>
   <button disabled={t.disabled} onClick={()=>save('snapshot')}>保存场景快照</button>
   {Object.entries(state.saved).map(([name,kind])=><div key={name} className="gs-history-item">
     <button disabled={t.disabled} onClick={()=>t.run({action:'restore',name})}>{kind==='bookmark'?'书签':'快照'} · {name}</button>
     <button disabled={t.disabled} aria-label={'删除 '+name} onClick={()=>{if(confirm('删除「'+name+'」？'))void t.run({action:'forget',name});}}>×</button>
   </div>)}
   <small>回到指定操作后的地图 · 最近 30 步</small>
   {[...state.history].reverse().map(h=><button key={h.step} disabled={t.disabled} title={new Date(h.time).toLocaleString()} onClick={()=>t.run({action:'replay',step:h.step})}>
    #{h.step} · {h.origin==='agent'?'Agent':'工作台'} · {labels[h.action]||h.action}</button>)}
 </WorkbenchMenu>;
}
