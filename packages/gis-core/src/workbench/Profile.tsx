import React from 'react';
export type ProfileData={horizontal:number;length:number|null;elevations:(number|null)[];points:[number,number][]};
export function Profile({data}:{data:ProfileData}){
 const valid=data.elevations.filter((v):v is number=>v!==null);
 if(!valid.length)return <small>剖面超出高程数据范围</small>;
 const min=Math.min(...valid),max=Math.max(...valid);
 const path=data.elevations.map((v,i)=>v===null?'':(i&&data.elevations[i-1]!==null?'L':'M')+
   (2+196*i/(data.elevations.length-1))+','+(62-57*(v-min)/Math.max(1,max-min))).join(' ');
 return <div className="gs-profile">
   <svg viewBox="0 0 200 68" role="img" aria-label="高程剖面"><path d="M2 3V64H198" fill="none" stroke="currentColor" opacity=".4"/><path d={path} fill="none" stroke="var(--gs-accent)" strokeWidth="2"/></svg>
   水平 {data.horizontal.toFixed(1)} m · {data.length===null?'存在空值':'沿地表 '+data.length.toFixed(1)+' m'}
   <small>高程 {min.toFixed(1)} 至 {max.toFixed(1)} m · {valid.length} 个有效采样</small>
 </div>;
}
