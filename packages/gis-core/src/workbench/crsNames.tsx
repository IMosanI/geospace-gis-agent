import React,{useEffect,useState} from 'react';
import {api} from './api.ts';

export const commonCrs = [
  ['EPSG:4326','WGS84'],['EPSG:4490','CGCS2000'],['EPSG:3857','Web 墨卡托'],
  ['EPSG:4214','北京54'],['EPSG:4610','西安80']
] as const;

const known=new Map<string,string>(commonCrs);
export function crsName(code:string, name?:string) {
  if(!code)return '';
  if(known.has(code))return known.get(code)!;
  const utm=/^EPSG:32([67])(\d\d)$/.exec(code);
  if(utm&&Number(utm[2])>=1&&Number(utm[2])<=60)return 'WGS84 / UTM '+Number(utm[2])+(utm[1]==='6'?'N':'S');
  if (name) {
    const label=name.replace(/WGS 84/g,'WGS84').replace(/China Geodetic Coordinate System 2000/g,'CGCS2000')
      .replace(/3-degree Gauss-Kruger CM (\d+)E/i,'3° 高斯投影 · 中央经线 $1°E')
      .replace(/3-degree Gauss-Kruger zone (\d+)/i,'3° 高斯投影 · 第 $1 带')
      .replace(/Gauss-Kruger CM (\d+)E/i,'6° 高斯投影 · 中央经线 $1°E')
      .replace(/Gauss-Kruger zone (\d+)/i,'6° 高斯投影 · 第 $1 带');
    known.set(code,label);
    return label;
  }
  return code;
}
export function CrsName({code}:{code:string}){
  const [entry,setEntry]=useState<any>(null);
  useEffect(()=>{
    if(!/^EPSG:\d+$/.test(code)||crsName(code)!==code)return;
    const abort=new AbortController();
    api('GET','/v1/crs/'+code,undefined,abort.signal).then(item=>{
      if(!abort.signal.aborted && item.name)setEntry(item);
    }).catch(()=>{});
    return ()=>abort.abort();
  },[code]);
  const label=crsName(code,entry?.code===code?entry?.name:undefined);
  return <>{label===code&&/^EPSG:/.test(code)?'其他坐标系':label}</>;
}
export function crsSearch(text:string){
  return text.trim().replace(/WGS\s*84/i,'WGS 84').replace(/国家大地坐标系|中国大地坐标系|大地2000/i,'CGCS2000')
    .replace(/^(?:web\s*)?墨卡托$/i,'3857').replace(/北京\s*54/i,'Beijing 1954').replace(/西安\s*80/i,'Xian 1980')
    .replace(/中央经线\s*(\d+)°?/,'CM $1E').replace(/高斯(?:投影)?/,'Gauss-Kruger').replace(/(\d+)度带/,'$1-degree');
}
export function CommonCrs({value,choose,disabled=false}:{value:string;choose:(code:string)=>void;disabled?:boolean}){
  return <div className="gs-common-crs" role="group" aria-label="常用坐标系">{commonCrs.map(([code,label])=>
    <button key={code} type="button" disabled={disabled} aria-pressed={value===code} onClick={()=>choose(code)}>{label}</button>)}</div>;
}
