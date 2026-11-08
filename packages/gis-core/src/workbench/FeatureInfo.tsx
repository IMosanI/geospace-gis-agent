import React,{useRef} from 'react';
import {useFloatingWindow} from './useFloatingWindow';
export function FeatureInfo({value,onClose}:{value:any;onClose:()=>void}){
 const element=useRef<HTMLDivElement>(null),header=useFloatingWindow(element);
 const position=value.__gsPosition,properties=value.__gsProperties;
 function rows(data:any){return Object.entries(data||{}).map(([key,val])=><div key={key}><span>{key}</span><b>{typeof val==='object'?JSON.stringify(val):String(val)}</b></div>);}
 return <div ref={element} className="gs-identify"><header {...header}>位置 / 要素属性<button onClick={onClose} aria-label="关闭要素信息">×</button></header>{position?<><h3>位置</h3>{rows(position)}{properties&&<><h3>要素属性</h3>{rows(properties)}</>}</>:rows(value)}</div>;
}
