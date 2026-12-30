import {SceneAnalysis} from './SceneAnalysis.tsx';
import React,{useEffect,useState} from 'react';
import type {Map as GlobeMap} from 'maplibre-gl';
import {projectCamera} from './globeLayers.mjs';

import {Profile,type ProfileData} from './Profile.tsx';
import {solarLight} from './globeTerrain.mjs';
type Sun={hour:number;day:number;enabled:boolean};
type Props={openLab:()=>void;points:[number,number][];path:string;
  sun:Sun;onSun:(v:Sun)=>void;measure:boolean;onMeasure:(v:boolean)=>void;count:number;profile?:ProfileData;disabled:boolean;
  map:GlobeMap;
  terrain?:string;
  exaggeration:number;
  shade:boolean;
  onShade:(value:boolean)=>void;
  unavailable:boolean;
};

export function SceneControls({openLab,points,path,sun,onSun,measure,onMeasure,count,profile,disabled,map,terrain,exaggeration,shade,onShade,unavailable}:Props){
  const [open,setOpen]=useState(false);
  const [view,setView]=useState(()=>projectCamera(map));
  useEffect(()=>{
    const read=()=>{
      const next=projectCamera(map);
      setView(last=>last.pitch===next.pitch&&last.bearing===next.bearing?last:next);
    };
    read();
    map.on('moveend',read);
    return ()=>{map.off('moveend',read);};
  },[map]);
  function pose(pitch:number,bearing=map.getBearing(),duration=360){
    const reduce=window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    map.easeTo({pitch,bearing,duration:reduce?0:duration});
  }
  const pitch=Math.round(view.pitch),bearing=Math.round((view.bearing+360)%360)%360;
  const light=solarLight(map.getCenter().lat,sun.day,sun.hour);
  function toggle(){if(open&&measure)onMeasure(false);setOpen(!open);}
  return <div className="gs-scene"  onKeyDown={e=>{if(e.key==='Escape'&&open)toggle();}}>
    <button className="gs-scene-toggle" aria-expanded={open} aria-label="三维视角与光照" onClick={toggle}>
      <svg width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="M1 16 8 4l4 7 3-5 4 10ZM5 9l3 2 2-3"/></svg>
      <b>{pitch}°</b><span>方位 {bearing}°</span> {open?'▴':'▾'}
    </button>
    {open&&<section aria-label="三维视角控制">
      <div className="gs-camera-row">
        <button onClick={()=>pose(0,0)}>正北俯视</button>
        <button onClick={()=>pose(45)}>斜视 45°</button>
        <button onClick={()=>pose(70)}>低视角</button>
      </div>
      <label>倾角 <input aria-label="三维倾角" type="range" min="0" max="85" value={pitch} onChange={e=>pose(+e.target.value,map.getBearing(),0)}/><output>{pitch}°</output></label>
      <div className="gs-camera-row">
        <button onClick={()=>pose(view.pitch,view.bearing-30)}>↶ 30°</button>
        <button onClick={()=>pose(view.pitch,0)}>朝北</button>
        <button onClick={()=>pose(view.pitch,view.bearing+30)}>↷ 30°</button>
      </div>
      <div className="gs-scene-source">{terrain?'地形 · '+terrain:unavailable?'所选高程图层已隐藏或不可用':'平坦地球 · 未启用 DEM'}</div>
      {terrain&&<label><input type="checkbox" checked={shade} onChange={e=>onShade(e.target.checked)}/> 山体阴影 <span>高程 {exaggeration}×</span></label>}
      {terrain&&shade&&<>
        <label><input type="checkbox" checked={sun.enabled} onChange={e=>onSun({...sun,enabled:e.target.checked})}/> 模拟日照</label>
        {sun.enabled&&<>
          <label>年积日<input type="range" min="1" max="365" value={sun.day} onChange={e=>onSun({...sun,day:+e.target.value})}/>{sun.day}</label>
          <label>太阳时<input type="range" min="0" max="23" value={sun.hour} onChange={e=>onSun({...sun,hour:+e.target.value})}/>{sun.hour} 时</label>
          <small>太阳高度 {light.altitude.toFixed(1)}° · {light.altitude<=0?'夜间无直射光':'方位 '+Math.round(light.azimuth)+'°'}</small>
        </>}
      </>}
      <button onClick={openLab}>三维场景实验室</button>
      {terrain&&<button disabled={disabled} aria-pressed={measure} onClick={()=>onMeasure(!measure)}>{measure?'结束测量':'地形剖面与测距'}</button>}
      {measure&&<small>{count===0?'在地形上点击起点':count===1?'点击终点':profile?'再点一次重新测量':'正在采样…'}</small>}
      {measure&&profile&&<Profile data={profile}/>}
      {terrain&&<SceneAnalysis map={map} path={path} points={points}/>}
      <small>右键拖动可旋转、倾斜。地形源与倍率在地图设置中调整。</small>
    </section>}
  </div>;
}
