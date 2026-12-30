import React,{useEffect,useState,useRef} from 'react';
import type {Map as Globe} from 'maplibre-gl';
import {api} from './api.ts';
import {rasterCorners} from './globeLayers.mjs';
type Props={map:Globe;path:string;points:[number,number][]};
const fmt=(v:number)=>v.toLocaleString('zh-CN',{maximumFractionDigits:1});
export function SceneAnalysis({map,path,points}:Props){
 const [mode,setMode]=useState('viewshed'),[level,setLevel]=useState(800),[observer,setObserver]=useState(1.7);
 const [data,setData]=useState<any>(),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const job=useRef<AbortController|null>(null);
 useEffect(()=>{
   setData(undefined);setError('');setBusy(false);
   return ()=>job.current?.abort();
 },[path,mode,level,observer,points]);
 useEffect(()=>{
   if(!data?.png)return;
   map.addSource('gs-analysis',{type:'image',url:'data:image/png;base64,'+data.png,coordinates:rasterCorners(data.bounds) as any});
   map.addLayer({id:'gs-analysis',type:'raster',source:'gs-analysis',paint:{'raster-resampling':'nearest','raster-fade-duration':0}},'gs-selection-fill');
   return ()=>{if(map.getLayer('gs-analysis'))map.removeLayer('gs-analysis');if(map.getSource('gs-analysis'))map.removeSource('gs-analysis');};
 },[map,data]);
 async function run(){
   const ctrl=new AbortController();job.current=ctrl;setBusy(true);setData(undefined);setError('');
   try{
     const result=await api('POST',path,{mode,level,observer,start:mode==='cut_fill'?undefined:points[0],end:points[1]},ctrl.signal);
     if(!ctrl.signal.aborted)setData(result);
   }catch(e:any){if(!ctrl.signal.aborted)setError(e.message);}
   finally{if(!ctrl.signal.aborted)setBusy(false);}
 }
 return <div className="gs-analysis">
   <label>地形分析<select aria-label="地形分析" value={mode} onChange={e=>{setData(undefined);setMode(e.target.value);}}>
     <option value="viewshed">可视域与遮挡</option><option value="sight">两点通视</option>
     <option value="cut_fill">挖填方</option><option value="flood">淹没范围</option>
   </select></label>
   {mode==='viewshed'||mode==='sight'?<label>观察高 m<input type="number" min="0" value={observer} onChange={e=>setObserver(+e.target.value)}/></label>:
   <label>{mode==='cut_fill'?'设计高程':'水面高程'} m<input type="number" value={level} onChange={e=>setLevel(+e.target.value)}/></label>}
   <small>{mode==='sight'?'用上方测距选两点，目标高度为地面':mode==='viewshed'?(points.length?'以测距起点观察':'默认从 DEM 中心观察，可用测距选起点'):mode==='flood'?(points.length?'仅计算与测距起点连通的区域':'计算全部低洼区，可用测距指定水源'):'全幅有效区域 · 平面设计高程'}</small>
   <button disabled={busy||mode==='sight'&&points.length!==2} onClick={data?()=>setData(undefined):run}>{busy?'计算中…':data?'清除结果':'运行分析'}</button>
   {error&&<small role="alert">{error}</small>}
   {data&&<div role="status">
     {mode==='viewshed'&&<>绿 · 可见 {fmt(data.visible_m2/1e4)} ha<br/>红 · 遮挡 {fmt(data.blocked_m2/1e4)} ha</>}
     {mode==='sight'&&<>{data.visible?'可通视':'地形遮挡'} · 最小净空 {fmt(data.clearance)} m</>}
     {mode==='cut_fill'&&<>橙 · 挖 {fmt(data.cut_m3)} m³<br/>蓝 · 填 {fmt(data.fill_m3)} m³</>}
     {mode==='flood'&&<>淹没 {fmt(data.flooded_m2/1e4)} ha<br/>水量 {fmt(data.volume_m3)} m³</>}
     <small>{data.width?data.width+' × '+data.height+' 网格估算':'97 点采样'} · 仅供初筛</small>
   </div>}
 </div>;
}
