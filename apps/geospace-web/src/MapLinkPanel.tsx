import React,{useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import type {MapLinkPort} from '@geospace/gis-core/workbench';
import {createMapLinkController} from './map-links.mjs';

const hosts:Record<string,string>={qgis:'QGIS','arcgis-pro':'ArcGIS Pro','geospace-web':'GeoSpace Web'};
type Row={session_id:string;host:string;kind:string;wgs84_extent:number[];selection_count?:number;sequence:number};
type State={role:string;ready:boolean;sources:Row[];sourceId:string;note:string;error:string;busy:boolean;last:Row|null};
const initial:State={role:'off',ready:false,sources:[],sourceId:'',note:'默认关闭。',error:'',busy:false,last:null};
async function request(method:string,path:string,body?:unknown,signal?:AbortSignal) {
  const deadline=new AbortController(),timer=setTimeout(()=>deadline.abort(),7000);
  const abort=()=>deadline.abort();
  if(signal?.aborted)abort();else signal?.addEventListener('abort',abort,{once:true});
  try {
    const response=await fetch('/api/geospace/request',{method:'POST',credentials:'same-origin',cache:'no-store',
      keepalive:path.endsWith('/close'),signal:deadline.signal,headers:{'content-type':'application/json'},
      body:JSON.stringify({method,path,...(body===undefined?{}:{body})})});
    if(!response.ok)throw new Error('无法连接当前工程的 GIS 服务。');
    const reply=await response.json();
    if(!(reply.status>=200&&reply.status<300))throw new Error(reply.status===404?'工程不存在或 GIS 服务尚不支持地图联动。':typeof reply.data?.detail==='string'?reply.data.detail:'服务拒绝了此次地图联动请求。');
    return reply.data;
  }catch(e:any){if(deadline.signal.aborted)throw new Error('地图联动请求已取消或超时。');throw e;}
  finally {clearTimeout(timer);signal?.removeEventListener('abort',abort);}
}
export function MapLinkPanel({projectId,port,opened,onRole}:{projectId:string;port:MapLinkPort;opened:boolean;onRole:(r:string)=>void}){
  const [state,update]=useState<State>(initial),[choice,setChoice]=useState('');
  const ref=useRef<ReturnType<typeof createMapLinkController>|null>(null),id=useId();
  useLayoutEffect(()=>{
    const c=createMapLinkController({projectId,port,call:request,alive:()=>document.visibilityState==='visible',notify:(s:State)=>{update(s);onRole(s.role);}});
    ref.current=c;
    const hide=()=>{if(document.visibilityState!=='visible')c.visibility();};
    const exit=()=>c.stop();
    document.addEventListener('visibilitychange',hide);window.addEventListener('pagehide',exit);
    return ()=>{document.removeEventListener('visibilitychange',hide);window.removeEventListener('pagehide',exit);c.dispose();ref.current=null;onRole('off');};
  },[port,projectId,onRole]);
  useEffect(()=>{if(opened)void ref.current?.refresh();},[opened,port]);
  const validChoice=state.sources.some(s=>s.session_id===choice);
  useEffect(()=>{if(!validChoice)setChoice('');},[validChoice]);
  return <section className="desk-map-link" aria-label="二维地图联动" data-role={state.role}>
    <div className="desk-map-link-head"><h3>二维地图联动</h3><strong>{{off:'已关闭',drive:'本机广播中',follow:'本机跟随中'}[state.role]}</strong></div>
    <p>只同步视域，或选中要素的总数和范围。不传几何、属性、像元或要素编号。</p>
    <div className="desk-link-controls">
      <button type="button" aria-pressed={state.role==='off'} onClick={()=>ref.current?.stop()}>关闭联动</button>
      <button type="button" aria-pressed={state.role==='drive'} disabled={!state.ready||state.role==='drive'} onClick={()=>ref.current?.drive()}>广播当前图面</button>
    </div>
    {state.role==='drive'&&<div className="desk-link-options"><span>广播内容</span>
       <button type="button" aria-pressed={state.last?.kind==='viewport'} onClick={()=>ref.current?.setKind('viewport')}>当前视域</button>
       <button type="button" aria-pressed={state.last?.kind==='selection'} onClick={()=>ref.current?.setKind('selection')}>所选要素范围</button></div>}
    <label htmlFor={id}>跟随来源</label>
    <div className="desk-link-choose"><select id={id} aria-label="选择地图联动来源" value={validChoice?choice:''} onChange={e=>setChoice(e.target.value)}>
      <option value="">选择一个正在广播的客户端</option>
      {state.sources.map(row=><option key={row.session_id} value={row.session_id}>{hosts[row.host]} · {row.session_id.slice(0,8)} · {row.kind==='selection'?'所选范围':'视域'}</option>)}
    </select><button type="button" disabled={state.busy} onClick={()=>void ref.current?.refresh()}>刷新来源</button></div>
    <button type="button" className="desk-link-follow" aria-pressed={state.role==='follow'} disabled={!state.ready||!validChoice||state.role==='follow'&&state.sourceId===choice} onClick={()=>ref.current?.follow(choice)}>跟随所选来源</button>
    <p role="status">{state.note}</p>
    {state.last&&<small className="desk-link-range">经纬度范围：{state.last.wgs84_extent.map(n=>Number(n.toFixed(5))).join('，')}{state.last.kind==='selection'?' · '+state.last.selection_count+' 个要素':''}</small>}
    {state.error&&<p role="alert" className="desk-link-error">{state.error}</p>}
    <small>跟随仅临时移动本机图面，不修改工程。停止时恢复原视图；切换工程、图面或隐藏网页会停止联动。</small>
  </section>;
}
