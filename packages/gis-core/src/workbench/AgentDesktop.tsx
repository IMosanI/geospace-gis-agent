import React,{useState,useEffect,useRef} from 'react';
import type {Project} from './api.ts';

export function AgentDesktop({project}:{project:Project}){
 const [sessions,list]=useState<any[]>([]);
 const [session,pick]=useState('');
 const [plan,preview]=useState<any>();
 const [selected,select]=useState<string[]>([]);
 const [name,title]=useState('GeoSpace '+new Date().toISOString().slice(0,16).replace('T',' '));
 const [created,layout]=useState('');
 const [picture,show]=useState('');
 const [confirm,ask]=useState('');
 const [message,tell]=useState('');
 const [busy,wait]=useState(false);
 const current=useRef<AbortController>();
 useEffect(()=>{void call('sessions');return()=>current.current?.abort()},[]);
 const labels:Record<string,string>={push:'将工程场景同步至 QGIS',pull:'用 QGIS 可见性更新当前图面',create:'创建原生排版'};
 function change(id:string){
   pick(id);preview(null);select([]);layout('');show('');ask('');
 }
 async function call(action:string){
  const ctrl=new AbortController();current.current=ctrl;wait(true);tell('');ask('');
  try{
   const response=await fetch('/api/agent/desktop',{method:'POST',headers:{'Content-Type':'application/json','X-GeoSpace-Desktop':'1'},
    body:JSON.stringify({action,session,project_id:project.id,revision:plan?.revision,confirm:confirm===action,name:action==='create'?name:created,ids:selected}),signal:ctrl.signal});
   if(response.status===403)throw Error('请使用本机 Web 入口及已授权的 QGIS 插件。');
   const data=await response.json();
   if(!response.ok)throw Error(data.error||'QGIS 调用失败');
   if(action==='sessions'){
    list(data.sessions);change(data.sessions[0]?.session||'');
    if(!data.sessions.length)tell('没有匹配的会话。请在 QGIS 选择同一工程，启用允许 MCP，再刷新。');
   }else if(action==='preview'){
    preview(data);select(data.layers.slice(0,1).map((l:any)=>l.id));
   }else if(data.png)show(data.png);
   else{
    if(action==='create')layout(data.name);
    if(action!=='open')preview(null);
    tell(action==='open'?'已打开 QGIS 布局设计器。':'操作完成。再次同步前请刷新预览。');
   }
  }catch(e:any){if(!ctrl.signal.aborted)tell(e.message)}finally{if(!ctrl.signal.aborted)wait(false)}
 }
 return <><h2>QGIS 桌面</h2><p>仅连接本机、同一服务地址和工程的已授权会话。修改 QGIS 后需在桌面保存工程。</p>
 <fieldset disabled={busy}>
 <button onClick={()=>call('sessions')}>刷新会话</button>
 {sessions.length>0&&<select aria-label="QGIS 会话" value={session} onChange={e=>change(e.target.value)}>
 {sessions.map(s=><option key={s.session} value={s.session}>{s.project} · {s.session.slice(0,6)}</option>)}</select>}
 {session&&<><button onClick={()=>call('preview')}>预览同步</button><button onClick={()=>call('canvas')}>查看桌面地图</button></>}
 {plan&&<>
 <h3>工程版本 {plan.revision} · 匹配 {plan.matched} 层 · {plan.bookmarks.length} 个书签</h3>
 <p>场景同步会写入分组、可见性、书签和历史摘要。反向操作仅更新匹配图层的可见性。</p>
 <button onClick={()=>ask('push')}>{labels.push}</button>
 <button disabled={!plan.layers.length||plan.layers.length>32} onClick={()=>ask('pull')}>{labels.pull}</button>
 <h3>期刊排版</h3><p>选择 1–6 个匹配的图层，每个图层单独成图。使用 180 mm 页面宽度和共用图例。</p>
 {plan.layers.map((l:any)=><label className="ga-row" key={l.id}><input type="checkbox" checked={selected.includes(l.id)}
 onChange={e=>{ask('');select(e.target.checked?[...selected,l.id]:selected.filter(id=>id!==l.id))}}/>{l.name} · 桌面{l.visible?'可见':'隐藏'}</label>)}
 <input aria-label="布局名称" value={name} maxLength={80} onChange={e=>{title(e.target.value);ask('')}}/>
 <button disabled={!selected.length||selected.length>6||!name.trim()} onClick={()=>ask('create')}>{labels.create}</button>
 </>}
 {confirm&&<div className="ga-consent"><b>{labels[confirm]}？</b><button onClick={()=>ask('')}>取消</button>
 <button className="ga-primary" onClick={()=>call(confirm)}>确认执行</button></div>}
 {created&&<div><strong>{created}</strong><button onClick={()=>call('layout-preview')}>预览版式</button><button onClick={()=>call('open')}>打开原生设计器</button></div>}
 </fieldset>
 <p role="status">{busy?'正在读取 QGIS…':message}</p>
 {picture&&<img style={{maxWidth:'100%'}} src={'data:image/png;base64,'+picture} alt="QGIS 渲染预览"/>}</>
}
