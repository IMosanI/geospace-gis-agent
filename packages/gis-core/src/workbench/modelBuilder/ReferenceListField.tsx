import {outputKind} from './processing.mjs';
import React from 'react';
export function ReferenceListField({slot,node,tool,graph,project,contents,catalog,onChange,onConnect,onDisconnect}:any){
 const rows=Array.isArray(node.parameters?.[slot])?node.parameters[slot]:[],kind=tool.reference_list_types?.[slot]||(slot==='rasters'?'raster':'vector'),weighted=tool.id==='raster.weighted_mean',named=['raster.calculator','raster.weighted_mean'].includes(tool.id);
 function update(values:any[]){const parameters={...node.parameters,[slot]:values};if(tool.id==='raster.calculator'&&slot==='rasters'&&values.length){delete parameters.source;onDisconnect(node.id,'source');}onChange({...node,parameters});}
 const outputType=(n:any)=>n.kind==='input'?contents[n.layer_id]?.kind:outputKind(catalog.find((t:any)=>t.id===n.tool_id),n);
 return <fieldset><legend>{slot==='rasters'?'指标栅格（可连接上游结果）':'附加图层（可连接上游结果）'}</legend>{rows.map((row:any,index:number)=>{
  const path=slot+':'+index,edge=graph.edges.find((e:any)=>e.target===node.id&&e.target_port===path),layer=project.layers.find((l:any)=>l.resource.kind===row.kind&&l.resource.id===row.id);
  return <fieldset key={index}><legend>输入 {index+1}</legend><label>来源<select aria-label={'模型列表来源 '+(index+1)} value={edge?'node:'+edge.source:layer?'layer:'+layer.id:''} onChange={e=>{
   const [type,id]=e.target.value.split(':');if(type==='node'){onConnect(id,node.id,path);return;}
   onDisconnect(node.id,path);const selected=project.layers.find((l:any)=>l.id===id),metadata={...row};for(const k of ['id','kind','version'])delete metadata[k];
   update(rows.map((r:any,i:number)=>i===index?{...metadata,...selected?.resource}:r));
  }}><option value="">选择图层或上游节点…</option><optgroup label="上游节点">{graph.nodes.filter((n:any)=>n.id!==node.id&&n.kind!=='output'&&outputType(n)===kind).map((n:any)=><option key={n.id} value={'node:'+n.id}>{n.label||n.tool_id}</option>)}</optgroup><optgroup label="工程图层">{project.layers.filter((l:any)=>contents[l.id]?.kind===kind).map((l:any)=><option key={l.id} value={'layer:'+l.id}>{l.name}</option>)}</optgroup></select></label>
  {named&&<><label>变量 / 指标名<input value={row.alias||''} onChange={e=>update(rows.map((r:any,i:number)=>i===index?{...r,alias:e.target.value}:r))}/></label><label>波段<input type="number" min={1} max={16} value={row.band??1} onChange={e=>update(rows.map((r:any,i:number)=>i===index?{...r,band:Number(e.target.value)}:r))}/></label></>}
  {weighted&&<label>权重<input type="number" min={0} step="any" value={row.weight??1} onChange={e=>update(rows.map((r:any,i:number)=>i===index?{...r,weight:Number(e.target.value)}:r))}/></label>}
  {index===rows.length-1&&<button onClick={()=>{onDisconnect(node.id,path);update(rows.slice(0,-1));}}>移除末项</button>}</fieldset>;
 })}<button disabled={rows.length>=8} onClick={()=>update([...rows,named?{alias:'R'+(rows.length+1),band:1,...(weighted?{weight:1}:{})}:{}])}>＋ 添加输入</button></fieldset>;
}
