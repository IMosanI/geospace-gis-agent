import React from 'react';
import {gridError,resourceKey,rasterRef} from './rasterGridForm.mjs';

export function RasterGridFields({value,onChange}:any){
  function change(key:string,next:any){onChange({...value,[key]:next});}
  const error=gridError(value);
  const width=!error?Math.round((value.bounds[2]-value.bounds[0])/value.cell_size):0;
  const height=!error?Math.round((value.bounds[3]-value.bounds[1])/value.cell_size):0;
  return <fieldset className="gs-raster-grid"><legend>自定义目标网格</legend>
    <label><span>目标坐标系</span><input aria-label="目标网格坐标系" value={value?.crs??''} placeholder="EPSG:32650" onChange={e=>change('crs',e.target.value)}/></label>
    <label><span>像元大小</span><input aria-label="目标网格像元大小" type="number" step="any" min="0" value={value?.cell_size??''} onChange={e=>change('cell_size',e.target.value===''?'':Number(e.target.value))}/></label>
    <small className="gs-muted">范围和像元大小均使用目标坐标系单位；投影通常为米，经纬度为度。</small>
    <div className="gs-raster-grid-bounds">{['西','南','东','北'].map((label,index)=><label key={label}><span>{label}</span><input aria-label={'目标网格'+label} type="number" step="any" value={value?.bounds?.[index]??''} onChange={e=>{const bounds=[...(value?.bounds||['','','',''])];bounds[index]=e.target.value===''?'':Number(e.target.value);change('bounds',bounds);}}/></label>)}</div>
    <small className="gs-muted">西、北为网格原点；宽高须为像元大小的整数倍，避免自动改变评价范围。</small>
    {!error&&<p role="status">{height} 行 × {width} 列 · 原点 ({value.bounds[0]}, {value.bounds[3]})</p>}
  </fieldset>;
}

export function NamedRasterInputs({value=[],layers,contents,onChange}:any){
  function change(index:number,patch:any){onChange(value.map((row:any,i:number)=>i===index?{...row,...patch}:row));}
  return <fieldset className="gs-raster-bindings"><legend>命名的输入图层</legend>
    {value.map((row:any,index:number)=><div className="gs-raster-input-row" key={index}>
      <label><span>变量名 {index+1}</span><input aria-label={'图层变量名 '+(index+1)} value={row.alias??''} maxLength={32} onChange={e=>change(index,{alias:e.target.value})}/></label>
      <label><span>图层 {index+1}</span><select aria-label={'计算图层 '+(index+1)} value={resourceKey(row)} onChange={e=>{const layer=layers.find((l:any)=>resourceKey(l.resource)===e.target.value);change(index,{...(rasterRef(layer)||{kind:'raster',id:''}),band:1});}}><option value="">选择栅格</option>{layers.map((layer:any)=><option key={layer.id} value={resourceKey(layer.resource)}>{layer.name}</option>)}</select></label>
      <label><span>波段 {index+1}</span><input aria-label={'计算波段 '+(index+1)} type="number" min={1} max={contents[layers.find((l:any)=>resourceKey(l.resource)===resourceKey(row))?.id]?.descriptor?.count??16} step={1} value={row.band??1} onChange={e=>change(index,{band:e.target.value===''?'':Number(e.target.value)})}/></label>
      <button type="button" aria-label={'移除计算图层 '+(index+1)} onClick={()=>onChange(value.filter((_:any,i:number)=>i!==index))}>移除</button>
    </div>)}
    <button type="button" disabled={value.length>=8||!layers.length} onClick={()=>{let i=1;while(value.some((r:any)=>r.alias==='R'+i))i++;onChange([...value,{...rasterRef(layers[0]),alias:'R'+i,band:1}]);}}>＋ 添加计算图层</button>
    <small className="gs-muted">最多 8 个图层；变量名区分大小写，例如 (company + tourism + foodhotel) / 3。</small>
  </fieldset>;
}
