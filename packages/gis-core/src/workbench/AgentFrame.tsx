import React,{useEffect,useState} from 'react';
import type {Project} from './api.ts';
import type {WorkspaceId} from './WorkbenchSidebar.tsx';
import {WorkspaceIcon} from './WorkbenchSidebar.tsx';
import {AgentTerrain} from './AgentTerrain.tsx';

import {AgentVectors} from './AgentVectors.tsx';
import {AgentStudy} from './AgentStudy.tsx';
import {AgentDesktop} from './AgentDesktop.tsx';
import type {MapLinkPort} from './MapLinkPort.ts';
type Entry={id:string;name:string};
export type Channel={vectors:()=>void;workflow:()=>void;study:()=>void;desktop:()=>void;scope:any;clear:()=>void;map:()=>void;figure:()=>void;tasks:()=>void;id:string;full:boolean;rename:(name:string)=>void;configure:()=>void;inspect:()=>void;compare:()=>void;upload:()=>void};
type Props={
 onVectorAdded:(receipt:any)=>Promise<void>;
 dimension?:React.ReactNode;port:MapLinkPort|null;project:Project|null;projects:Project[];full:boolean;split:boolean;
 choose:(id:string)=>void;create:()=>void;upload:()=>void;drop:(files:File[])=>void;
 leave:(page:WorkspaceId)=>void;toggleMap:()=>void;contents:Record<string,any>;
 children:(channel:Channel)=>React.ReactNode;
};
const paths={
 panel:'M3 4h18v16H3zM9 4v16',plus:'M12 5v14M5 12h14',
 chat:'M3 4h18v13H9l-6 4z',map:'M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3zM9 3v15M15 6v15',
 data:'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
 chart:'M3 3v18h18M7 16v-4m5 4V6m5 10V9',mountain:'M2 19l7-14 5 9 3-5 5 10zM6 11l3 1 2-3',
 gear:'M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2M5 12a7 7 0 1 1 14 0 7 7 0 1 1-14 0M9 12a3 3 0 1 1 6 0 3 3 0 1 1-6 0',
};
const icon=(name:keyof typeof paths)=><WorkspaceIcon path={paths[name]}/>;
const primary={id:'',name:'工程主对话'};
function read(key:string){
 try{
  const {items,id}=JSON.parse(localStorage.getItem(key)||'{}');
  const list:Entry[]=items.filter((t:Entry)=>/^[a-f0-9]{32}$/.test(t.id)&&typeof t.name==='string');
  return {items:list,id:list.some(t=>t.id===id)?String(id):''};
 }catch{return {items:[] as Entry[],id:''}}
}
export function AgentFrame({onVectorAdded,dimension,port,project,projects,full,split,choose,create,upload,drop,leave,toggleMap,contents,children}:Props){
 const key='geospace:threads:'+project?.id;
 const [threads,set]=useState(()=>read(key));
 const active=React.useRef(threads);
 useEffect(()=>()=>{active.current={items:[],id:''}},[]);
 const [side,show]=useState(()=>window.innerWidth>900);
 const [tool,open]=useState('');
 const [scope,attach]=useState<any>(null);
 const [warning,warn]=useState('');
 const narrow=()=>window.innerWidth<=900||split;
 const closeSide=()=>{if(narrow())show(false)};
 const store=(items:Entry[],id:string)=>{
   active.current={items,id};set({items,id});
   try{localStorage.setItem(key,JSON.stringify({items,id}))}catch{warn('本地存储不可用，会话列表仅在当前页面有效。')}
 };
 const select=(id:string,items=threads.items)=>{store(items,id);attach(null);open('');closeSide()};
 const add=()=>{
   const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('');
   select(id,[{id,name:'新对话'},...threads.items]);
 };
 const rename=(name:string)=>{
   if(threads.id&&active.current.id===threads.id&&threads.items.find(t=>t.id===threads.id)?.name==='新对话')
     store(threads.items.map(t=>t.id===threads.id?{...t,name:name.trim().slice(0,32)}:t),threads.id);
 };
 useEffect(()=>{if(split)show(false)},[split]);
 useEffect(()=>{if(!full)open('')},[full]);
 const toggle=(name:string)=>{open(old=>old===name?'':name);closeSide()};
 const channel={vectors:()=>toggle('vectors'),workflow:()=>leave('modeling'),scope,clear:()=>attach(null),study:()=>toggle('study'),desktop:()=>toggle('desktop'),map:toggleMap,figure:()=>leave('cartography'),tasks:()=>leave('tasks'),id:threads.id,full,rename,inspect:()=>toggle('context'),compare:()=>toggle('terrain'),configure:()=>leave('model-config'),upload};
 const current=threads.items.find(t=>t.id===threads.id)||primary;
 return <div className={full?'ga-frame':'ga-pass'} data-open={side} onDragOver={e=>{if(full&&project&&e.dataTransfer.types.includes('Files'))e.preventDefault()}}
  onDrop={e=>{if(full&&e.dataTransfer.files.length){e.preventDefault();e.stopPropagation();if(project)drop(Array.from(e.dataTransfer.files))}}}
  onKeyDown={e=>{if(e.key==='Escape'&&full&&!e.defaultPrevented){
   if(tool){e.preventDefault();open('')}else if(side&&narrow()){e.preventDefault();show(false)}
  }}}>
  {full&&side&&<><button className="ga-shade" aria-label="收起导航" onClick={()=>show(false)}/>
  <nav className="ga-side" aria-label="Agent 导航">
   <strong>{icon('data')} GeoSpace <span>Agent</span></strong>
   <label>工程<select aria-label="Agent 工程" value={project?.id||''} onChange={e=>choose(e.target.value)}>
    {!project&&<option value="">选择工程</option>}{projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
   <button onClick={create}>{icon('plus')}新建工程</button>
   <button disabled={!project} onClick={upload}>{icon('data')}导入数据</button>
   <button disabled={!project} onClick={channel.vectors} aria-current={tool==='vectors'?'page':undefined}>{icon('map')}获取矢量数据</button>
   <button disabled={!project} onClick={()=>toggle('context')}>{icon('map')}空间上下文</button>
   <button disabled={!project} onClick={channel.study}>{icon('chart')}空间比较与交付</button>
   <button disabled={!project} onClick={channel.workflow}>{icon('panel')}图形工作流编辑器</button>
   <button disabled={!project} onClick={channel.desktop}>{icon('panel')}QGIS 桌面</button>
   <button disabled={!project} onClick={()=>toggle('terrain')}>{icon('mountain')}水位方案对比</button>
   <div className="ga-group">工程会话<button aria-label="新建对话" disabled={!project} onClick={add}>{icon('plus')}</button></div>
   <div className="ga-list">{project&&[...threads.items,primary].map(t=><button key={t.id} onClick={()=>select(t.id)} aria-current={current.id===t.id?'page':undefined}>{icon('chat')}<span>{t.name}</span></button>)}</div>
   <button onClick={()=>leave('tasks')}>{icon('chart')}任务与成果</button>
   <button onClick={()=>leave('cartography')}>{icon('map')}学术制图</button>
   <button onClick={channel.configure}>{icon('gear')}模型配置</button>
  </nav></>}
  <div className={full?'ga-main':'ga-pass'}>
   {full&&<><div className="ga-head">
    <button aria-label="切换导航栏" aria-expanded={side} onClick={()=>show(!side)}>{icon('panel')}</button>
    <b>{project?.name||'GeoSpace'} · {current.name}</b>
    <button disabled={!project} onClick={add} aria-label="新建空间对话">{icon('plus')}</button>
    {split&&dimension}
    <button className="ga-canvas-toggle" disabled={!project} onClick={toggleMap}>{icon('map')}{split?'收起地图':'并排地图'}</button>
    <button onClick={()=>leave('map')}>返回工作台</button>
   </div>{warning&&<p role="alert">{warning}</p>}
   {!project&&<button onClick={create}>新建工程开始对话</button>}</>}
   <div className={full?'ga-body':'ga-pass'} hidden={full&&!!tool}>{children(channel)}</div>
   {full&&tool&&<section className="ga-tool">
    <button onClick={()=>open('')}>‹ 返回对话</button>
    {tool==='vectors'&&project?<AgentVectors key={project.id} project={project} contents={contents} port={port} onAdded={onVectorAdded} map={()=>leave('map')}/>:
     tool==='study'&&project?<AgentStudy project={project} contents={contents} port={port} attach={v=>{attach(v);open('')}}/>:
     tool==='desktop'&&project?<AgentDesktop project={project}/>:
     tool==='terrain'&&project?<AgentTerrain project={project} contents={contents}/>:<>
    <h2>空间上下文</h2>
    <p>地图坐标系 {project?.view.crs} · {project?.layers.length} 个图层</p>
    {project?.layers.map(l=>{
      const d=contents[l.id]?.descriptor;
      return <details key={l.id}><summary>{l.name} · {l.resource.kind} · {l.visible?'可见':'隐藏'}</summary>
       <p>版本 {l.resource.version} · 坐标系 {d?.crs||'未提供'}</p>
       {d?.width&&<p>{d.width} × {d.height} 像元 · {d.count} 波段</p>}
       {Array.isArray(d?.bounds)&&<p>范围 {d.bounds.join('，')}</p>}
      </details>
    })}<p>在输入框键入 @ 引用工程数据。切换到工作台可框选要素并发送给助手。</p></>}
   </section>}
  </div>
 </div>
}
