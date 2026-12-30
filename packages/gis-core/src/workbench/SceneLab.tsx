import React,{useEffect,useRef,useState} from 'react';
import type {Content,Project} from './api.ts';
import {solarLight} from './globeTerrain.mjs';
import type {sceneRenderer} from './sceneRenderer.mjs';
type Props={project:Project;contents:Record<string,Content>;close:()=>void};
export function SceneLab({project,contents,close}:Props){
 const dialog=useRef<HTMLDialogElement>(null),host=useRef<HTMLDivElement>(null);
 const engine=useRef<ReturnType<typeof sceneRenderer>>();
 const [name,setName]=useState('正在准备场景…'),[error,setError]=useState(''),[ready,setReady]=useState(false);
 const [day,setDay]=useState(90),[hour,setHour]=useState(9),[shadow,setShadow]=useState(true),[track,setTrack]=useState(true),[haze,setHaze]=useState(true);
 const light=solarLight(project.view.center[1],day,hour);
 useEffect(()=>{
   dialog.current!.showModal();
   let alive=true;
   import('./sceneRenderer.mjs').then(({sceneRenderer})=>{
     if(!alive)return;
     engine.current=sceneRenderer(host.current!,project,contents,setName);
     setReady(true);
   }).catch(e=>setError(e.message));
   return ()=>{alive=false;engine.current?.close();dialog.current?.close();};
 },[]);
 useEffect(()=>{engine.current?.update(day,hour,shadow,track,haze);},[ready,day,hour,shadow,track,haze]);
 async function read(input:HTMLInputElement,texture=false){
   const files=Array.from(input.files||[]);input.value='';
   if(!files.length||!engine.current)return;
   setError('');
   try{if(texture)await engine.current.texture(files[0]);else await engine.current.open(files);}
   catch(e:any){setError(e.message);}
 }
 return <dialog className="gs-lab" ref={dialog} onCancel={close} aria-label="三维场景实验室">
   <div className="gs-lab-canvas" ref={host}/>
   <aside>
     <header><strong>三维场景实验室</strong><button onClick={close}>返回地图</button></header>
     <b>{name}</b>
     <small>以当前地图中心纬度计算 · 本地预览</small>
     <div className="gs-lab-files">
       <label>模型 / 点云<input hidden disabled={!ready} type="file" multiple aria-label="模型或点云" onChange={e=>read(e.target)}/></label>
       <label>3D Tiles 目录<input hidden disabled={!ready} type="file" multiple {...{webkitdirectory:''}} aria-label="瓦片目录" onChange={e=>read(e.target)}/></label>
       <label>贴材质<input hidden disabled={!ready} type="file" accept="image/png,image/jpeg" aria-label="材质图片" onChange={e=>read(e.target,true)}/></label>
       <button onClick={()=>engine.current?.reset()}>重置视角</button>
     </div>
     <small>GLB、glTF、PLY、XYZ · 本地 tileset.json 与依赖文件一起选择</small>
     {error&&<p role="alert">{error}</p>}
     <label>年积日 <input type="range" min="1" max="365" value={day} onChange={e=>setDay(+e.target.value)}/>{day}</label>
     <label>太阳时 <input type="range" min="0" max="23.75" step=".25" value={hour} onChange={e=>setHour(+e.target.value)}/>{Math.floor(hour)}:{String(hour%1*60).padStart(2,'0')}</label>
     <small>太阳高度 {light.altitude.toFixed(1)}° · 方位 {light.azimuth.toFixed(1)}°</small>
     <label><input type="checkbox" checked={shadow} onChange={e=>setShadow(e.target.checked)}/> 建筑与模型投影</label>
     <label><input type="checkbox" checked={track} onChange={e=>setTrack(e.target.checked)}/> 太阳轨迹</label>
     <label><input type="checkbox" checked={haze} onChange={e=>setHaze(e.target.checked)}/> 大气薄雾</label>
     <small>拖动旋转 · 滚轮缩放 · 右键平移<br/>局部坐标预览，退出后释放模型。</small>
   </aside>
 </dialog>;
}
