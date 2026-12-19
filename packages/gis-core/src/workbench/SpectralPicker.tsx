import React,{useEffect,useRef,useState} from 'react';
import {rasterDisplayDefaults} from './rasterStyle.mjs';
import type {RasterDisplay} from '../contracts.generated.ts';

export function SpectralPicker({info,value,onChange}:{info:any;value?:RasterDisplay|null;onChange:(v:RasterDisplay|null)=>void}){
 const [sensor,setSensor]=useState(''),canvas=useRef<HTMLCanvasElement>(null);
 const roles=info.templates?.[sensor]||info.roles;
 const channels=value?.mode==='single'?[value.band,value.band,value.band]:value?[value.red,value.green,value.blue]:info.rgb;
 const presets:Record<string,number[]>={'真彩色':[roles.red,roles.green,roles.blue],'标准假彩色':[roles.nir,roles.red,roles.green],'短波红外':[roles.swir2,roles.swir1,roles.red]};
 function apply(indices:number[]){
   const base=rasterDisplayDefaults({count:info.names.length},indices.length===1?'single':'rgb');
   onChange({...base,stretch:'percentile',...(indices.length===1?{band:indices[0]}:{red:indices[0],green:indices[1],blue:indices[2]})} as RasterDisplay);
 }
 useEffect(()=>{
   const ctx=canvas.current?.getContext('2d');
   if(!ctx||!info.samples||channels.length!==3||channels.some((i:number)=>!info.samples[i-1]))return;
   const [h,w]=info.shape,img=ctx.createImageData(w,h),bands=channels.map((i:number)=>atob(info.samples[i-1]));
   for(let i=0;i<h*w;i++){
     for(let k=0;k<3;k++)img.data[4*i+k]=bands[k].charCodeAt(i);
     img.data[4*i+3]=bands.every((b:string)=>b.charCodeAt(i)>0)?255:0;
   }
   ctx.putImageData(img,0,0);
 },[info,value]);
 return <fieldset className="gs-spectral"><legend>光谱通道 · {sensor||info.sensor||'按波段名称'}</legend>
   <small>识别依据 · {info.basis}</small>
   {!!Object.keys(info.templates||{}).length&&<label>传感器<select value={sensor} onChange={e=>{const s=e.target.value;setSensor(s);const r=info.templates[s];if(r?.red&&r.green&&r.blue)apply([r.red,r.green,r.blue]);else onChange(null);}}>
     <option value="">自动识别</option>{Object.keys(info.templates).map(s=><option key={s}>{s}</option>)}</select></label>}
   {info.warning&&!sensor&&<small role="status">{info.warning}</small>}
   <div>{Object.entries(presets).map(([label,ids])=><button type="button" key={label} title={ids.every(Boolean)?ids.join(' / '):'缺少所需波段或存在歧义'} disabled={!ids.every(Boolean)} onClick={()=>apply(ids)}>{label}</button>)}
   <button type="button" onClick={()=>apply([roles.nir||channels[0]||1])}>单波段</button></div>
   {info.samples&&channels.length===3&&<>
    {['红','绿','蓝'].slice(0,value?.mode==='single'?1:3).map((label,i)=><label key={i}>{value?.mode==='single'?'显示波段':label+'通道'}<select value={channels[i]} onChange={e=>{const next=channels.slice();next[i]=Number(e.target.value);apply(value?.mode==='single'?[next[0]]:next);}}>
    {info.names.map((n:string,k:number)=><option key={k} value={k+1}>{k+1} · {n}</option>)}</select></label>)}
    <canvas ref={canvas} width={info.shape[1]} height={info.shape[0]} aria-label="通道抽样预览" style={{display:'block',margin:'6px auto',maxWidth:'100%'}}/>
    <small>抽样预览 · 2%–98% 拉伸</small>
   </>}
   <button type="button" onClick={()=>{setSensor('');onChange(null);}}>恢复自动识别</button>
 </fieldset>;
}
