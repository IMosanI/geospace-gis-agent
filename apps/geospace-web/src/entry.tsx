import React,{useState,useEffect,useRef} from 'react';
import {createRoot} from 'react-dom/client';
import {Workbench} from '@geospace/gis-core/workbench';
import {StandaloneAssistant} from './StandaloneAssistant';

function CompactAssistant(){
 const [project,setProject]=useState<any>(null),[error,setError]=useState('');
 const id=new URLSearchParams(location.search).get('project_id');
 useEffect(()=>{fetch('/api/geospace/request',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({method:'GET',path:'/v1/projects/'+id})}).then(r=>r.json()).then(v=>{if(v.status!==200)throw new Error('工程不存在或GIS服务未就绪');setProject(v.data);}).catch(e=>setError(e.message));},[id]);
 return <main className="compact-assistant"><header><strong>GeoSpace · {project?.name||'GIS 助手'}</strong><a target="_blank" rel="noreferrer" href={'/?project_id='+encodeURIComponent(id||'')+'&panel=model'}>模型审查</a></header>{error?<p role="alert">{error}</p>:project?<StandaloneAssistant key={project.id} project={project}/>:<p>正在连接工程…</p>}</main>;
}
function App(){
 const [open,setOpen]=useState(false),[components,setComponents]=useState<any[]>([]),[error,setError]=useState('');
 const load=()=>fetch('/api/app/components').then(r=>r.json()).then(v=>setComponents(v.components));
 return <><header className="app-header"><strong>◎ GeoSpace</strong><span>地理分析工作台</span><button onClick={()=>{setOpen(!open);void load();}}>扩展管理</button></header><main><Workbench renderAssistant={(project,context)=><StandaloneAssistant agentDraft={context?.agentDraft} key={project?.id||'none'} project={project}/>}/></main>{open&&<div className="app-components" role="dialog" aria-label="扩展管理"><header><strong>扩展管理</strong><button onClick={()=>setOpen(false)}>关闭</button></header>{error&&<p role="alert">{error}</p>}{components.map(c=><label key={c.id}><input type="checkbox" checked={c.enabled} onChange={async e=>{try{const r=await fetch('/api/app/components',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({id:c.id,enabled:e.target.checked})});const v=await r.json();if(!r.ok)throw new Error(v.error);setComponents(v.components);setError('');}catch(e:any){setError(e.message);}}}/><span><strong>{c.name}</strong><small>{c.description}</small></span></label>)}</div>}</>;
}
createRoot(document.getElementById('root')!).render(new URLSearchParams(location.search).get('view')==='assistant'?<CompactAssistant/>:<App/>);
