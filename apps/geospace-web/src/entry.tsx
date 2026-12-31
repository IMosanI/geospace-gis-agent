import React,{useState,useEffect} from 'react';
import {createRoot} from 'react-dom/client';
import {Workbench} from '@geospace/gis-core/workbench';
import {StandaloneAssistant} from './StandaloneAssistant';
import type {ModelUsage} from './ModelControls';
import {ModelConfigWorkspace} from './ModelConfigWorkspace';
import {MobileWorkbench} from './MobileWorkbench';
import {useGeoSpaceTheme} from './theme';
import {ThemeToggleButton} from './ThemeToggleButton';
import {DesktopSessions} from './DesktopSessions';

function CompactAssistant(){
 const [project,setProject]=useState<any>(null),[error,setError]=useState('');
 const [theme,toggleTheme]=useGeoSpaceTheme();
 const id=new URLSearchParams(location.search).get('project_id');
 useEffect(()=>{fetch('/api/geospace/request',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({method:'GET',path:'/v1/projects/'+id})}).then(r=>r.json()).then(v=>{if(v.status!==200)throw new Error('工程不存在或GIS服务未就绪');setProject(v.data);}).catch(e=>setError(e.message));},[id]);
 return <main className="compact-assistant"><header><strong>GeoSpace · {project?.name||'GIS 助手'}</strong><div className="compact-assistant-actions">{project&&<DesktopSessions key={project.id} project={project}/>}<a target="_blank" rel="noreferrer" href={'/?project_id='+encodeURIComponent(id||'')+'&workspace=modeling'}>模型审查</a><ThemeToggleButton theme={theme} onToggle={toggleTheme} variant="desktop"/></div></header>{error?<p role="alert">{error}</p>:project?<StandaloneAssistant key={project.id} project={project}/>:<p>正在连接工程…</p>}</main>;
}

function ComponentsWorkspace({onChanged}:{onChanged:()=>void}){
 const [components,setComponents]=useState<any[]|null>(null);
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 async function update(change?:{id:string;enabled:boolean},signal?:AbortSignal){
  setBusy(true);
  setError('');
  try{
   const response=await fetch('/api/app/components',change?{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(change),signal}:{signal});
   const value=await response.json();
   if(!response.ok)throw new Error(value.error);
   setComponents(value.components);
   if(change)onChanged();
  }catch(reason:any){if(!signal?.aborted)setError(reason.message);}
  finally{if(!signal?.aborted)setBusy(false);}
 }
 useEffect(()=>{
  const controller=new AbortController();
  void update(undefined,controller.signal);
  return()=>controller.abort();
 },[]);
 return <section aria-label="功能扩展模块">
  <h2>功能扩展模块</h2>
  {error&&<p className="gs-error" role="alert">{error}</p>}
  {!components&&(busy?<p role="status">正在读取功能模块…</p>:<button onClick={()=>void update()}>重新读取</button>)}
  <div className="app-component-grid">
    {components?.map(component=><label key={component.id}>
      <input type="checkbox" checked={component.enabled} disabled={busy}
        onChange={event=>void update({id:component.id,enabled:event.target.checked})}/>
      <span><strong>{component.name}</strong><small>{component.description}</small></span>
    </label>)}
  </div>
 </section>;
}

function App(){
 const [usage,setUsage]=useState<ModelUsage>();
 const [theme,toggleTheme]=useGeoSpaceTheme();
 return <Workbench host="web" theme={theme} headerActions={(project,mapLink)=><>{project&&<DesktopSessions key={project.id} project={project} mapLink={mapLink}/>}<ThemeToggleButton theme={theme} onToggle={toggleTheme} variant="desktop"/></>} extensionsPanel={onChanged=><ComponentsWorkspace onChanged={onChanged}/>} modelSettings={<ModelConfigWorkspace usage={usage}/>}
  renderAssistant={(project,context)=><StandaloneAssistant onUsage={setUsage} channel={context?.channel} agentDraft={context?.agentDraft} key={project?.id||'none'} project={project}/>}/>;
}
const activeView=new URLSearchParams(location.search).get('view');
createRoot(document.getElementById('root')!).render(activeView==='assistant'?<CompactAssistant/>:activeView==='mobile'?<MobileWorkbench/>:<App/>);
