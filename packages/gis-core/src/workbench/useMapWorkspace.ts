import {useRef,useState,useEffect} from 'react';
import type {MapFrame,MapWorkspace,MapView} from '../contracts.generated.ts';
import type {Project} from './api.ts';
import {api} from './api.ts';
import {arrange,initialWorkspace,moveCamera} from './mapWorkspace.mjs';

type Edit=(ws:MapWorkspace)=>MapWorkspace;
export function useMapWorkspace(project:Project|null,current:React.MutableRefObject<Project|null>,setProject:(p:Project)=>void,failure:(e:any)=>void){
 const single=useRef<{id:string;view?:MapView}|null>(null);
 function interact(){
   if(project&&!workspace&&single.current?.id!==project.id)single.current={id:project.id};
 }
 function rememberView(view:Partial<MapView>){
   if(project&&single.current?.id===project.id)single.current.view={...project.view,...view};
 }
 useEffect(()=>{single.current=null;},[project?.id]);
 const [,render]=useState(0);
 const pending=useRef<{id:string;value:MapWorkspace;timer?:ReturnType<typeof setTimeout>;saving?:Promise<void>}|null>(null);
 const draft=pending.current;
 const workspace:MapWorkspace|null=project&&draft?.id===project.id?draft.value:project?.workspace||null;
 const active=workspace?.panes.find(p=>p.id===workspace.active_pane_id);
 async function flush(retry=true):Promise<void>{
   const job=pending.current;
   if(!job)return;
   clearTimeout(job.timer);
   if(job.saving){await job.saving;return flush();}
   const p=current.current;
   if(!p||p.id!==job.id){pending.current=null;return;}
   const value=job.value;
   job.saving=(async()=>{
     const path='/v1/projects/'+p.id;
     try{
       const saved:Project=await api('PATCH',path,{revision:p.revision,workspace:value});
       if(current.current?.id===p.id&&current.current.revision<=saved.revision){
         current.current=saved;setProject(saved);
       }
       if(job.value===value&&pending.current===job)pending.current=null;
     }catch(e:any){
       if(e.status===409){
         const latest:Project=await api('GET',path);
         if(current.current?.id===p.id){
           current.current=latest;setProject(latest);
           // Retry only if another operation left the saved layout untouched.
           if(retry&&JSON.stringify(latest.workspace)===JSON.stringify(p.workspace)&&JSON.stringify(latest.layers)===JSON.stringify(p.layers))return;
         }
       }
       if(pending.current===job)pending.current=null;
       render(v=>v+1);
       throw e;
     }finally{job.saving=undefined;}
   })();
   await job.saving;
   if(pending.current===job)return flush(job.value!==value);
 }
 function update(fn:Edit){
   const p=current.current;
   if(!p||p.id!==project?.id)return;
   const state=pending.current;
   const job=state?.id===p.id?state:{id:p.id,value:(p.workspace||initialWorkspace(p,single.current?.id===p.id?single.current.view:null)) as MapWorkspace,timer:undefined as ReturnType<typeof setTimeout>|undefined};
   job.value=fn(job.value);pending.current=job;
   clearTimeout(job.timer);
   job.timer=setTimeout(()=>void flush().catch(failure),240);
   render(v=>v+1);
 }
 useEffect(()=>()=>{void flush().catch(failure);},[]);
 function patch(fn:(p:MapFrame)=>MapFrame){
   update(ws=>({...ws,panes:ws.panes.map(p=>p.id===ws.active_pane_id?fn(p):p)}));
 }
 function camera(id:string,change:Partial<MapView>,manual=true){
   update(ws=>{
     const pane=ws.panes.find(p=>p.id===id);
     return pane?moveCamera(ws,id,{...pane.view,...change},manual):ws;
   });
 }
 function layout(key:MapWorkspace['layout']){
   update(ws=>arrange(ws,key));
 }
 function visibility(values:Record<string,boolean>){
   patch(p=>{
     const assigned=new Set(p.layers.map(row=>row.layer_id));
     const additions=Object.keys(values).filter(id=>values[id]&&!assigned.has(id));
     return {...p,layers:[
       ...p.layers.map(row=>({...row,visible:values[row.layer_id]??row.visible})),
       ...additions.map(layer_id=>({layer_id,visible:true,style_override:null}))
     ]};
   });
 }
 return {resetCamera:()=>{single.current=null;},workspace,active,interact,rememberView,update,patch,layout,visibility,camera,flush};
}
export type PaneManager=ReturnType<typeof useMapWorkspace>;
