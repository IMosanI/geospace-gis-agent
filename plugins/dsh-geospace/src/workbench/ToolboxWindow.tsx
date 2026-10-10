import React,{useRef} from 'react';
import {useFloatingWindow} from './useFloatingWindow';
import {toolName,toolDescription} from './api';
import type {Tool} from './api';
export function ToolboxWindow({tools,search,onSearch,onRun,onClose}:{tools:Tool[];search:string;onSearch:(value:string)=>void;onRun:(tool:Tool)=>void;onClose:()=>void}){
 const element=useRef<HTMLDivElement>(null),header=useFloatingWindow(element);
 return <div ref={element} className="gs-toolbox"><header {...header}>分析工具<button onClick={onClose} aria-label="关闭分析工具">×</button></header><input aria-label="搜索GIS工具" placeholder="搜索名称或分析任务" value={search} onChange={e=>onSearch(e.target.value)}/><p>{tools.length} 项已接入分析工具 · 更多算法见QGIS工具库</p><div>{tools.filter(tool=>(toolName(tool)+toolDescription(tool)+tool.name+tool.description+tool.id).toLowerCase().includes(search.toLowerCase())).map(tool=><button key={tool.id} onClick={()=>onRun(tool)}><strong>{toolName(tool)}</strong><small>{toolDescription(tool)}</small></button>)}</div></div>;
}
