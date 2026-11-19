import {OpacityControl} from './OpacityControl';
import React,{useMemo} from 'react';
import {graduatedModel,graduationRows,numericVectorFields,VECTOR_PALETTES} from './vectorClassification.mjs';

function geometryKinds(collection:any, types?:string[]){
 const kinds=new Set<string>();
 function add(geometry:any){
  if(geometry?.type==='GeometryCollection')geometry.geometries?.forEach(add);
  else if(geometry?.type)kinds.add(geometry.type.replace(/^Multi/,''));
 }
 types?.forEach(type=>add({type}));
 if(!kinds.size)(collection?.type==='Feature'?[collection]:collection?.features||[]).forEach((feature:any)=>add(feature.geometry));
 return {point:kinds.has('Point'),line:kinds.has('LineString'),polygon:kinds.has('Polygon')};
}

export function VectorLegend({model,compact=false}:{model:any;compact?:boolean}){
 if(!model)return null;
 return <div className={compact?'gs-vector-legend compact':'gs-vector-legend'} aria-label="矢量分级图例"><strong>{model.field}</strong>{graduationRows(model).map((row:any,index:number)=><div key={index}><span style={{background:row.color}}/><span>{row.label}</span><small>{row.count}</small></div>)}{model.missing>0&&<div><span style={{background:model.missingColor}}/><span>无数值 / 缺失</span><small>{model.missing}</small></div>}<p>{model.valid} 个数值 · {model.breaks.length} 级{model.breaks.length<model.requested?'（重复边界已合并）':''}</p></div>;
}

export function VectorStyleEditor({geojson,geometryTypes,value,onChange}:{geojson:any;geometryTypes?:string[];value:any;onChange:(patch:any)=>void}){
 const fields=useMemo(()=>numericVectorFields(geojson),[geojson]),settings=value.classification;
 const {point,line,polygon}=useMemo(()=>geometryKinds(geojson,geometryTypes),[geojson,geometryTypes]);
 let model:any=null,error='';try{model=graduatedModel(geojson,settings);}catch(e:any){error=e.message;}
 const update=(patch:any)=>onChange({classification:{...settings,...patch}});
 function mode(next:string){onChange({classification:next==='single'?null:{field:fields[0]?.name,method:'equal_interval',classes:5,palette:'blues',missing_color:'#8b929c'}});}
 return <><label>显示方式<select aria-label="矢量显示方式" value={settings?'graduated':'single'} onChange={e=>mode(e.target.value)}><option value="single">单色</option><option value="graduated" disabled={!fields.length}>按数值字段分级</option></select></label>
 {!settings?(polygon&&<label>填充色<input aria-label="矢量填充色" type="color" value={value.color} onChange={e=>onChange({color:e.target.value})}/></label>):<><label>数值字段<select aria-label="矢量分级字段" value={settings.field} onChange={e=>update({field:e.target.value})}>{fields.map((field:any)=><option key={field.name} value={field.name}>{field.name} · {field.count} 个数值</option>)}</select></label><label>分级方法<select aria-label="矢量分级方法" value={settings.method} onChange={e=>update({method:e.target.value})}><option value="equal_interval">等间隔</option><option value="quantile">分位数</option></select></label><label>级数<select aria-label="矢量分级级数" value={settings.classes} onChange={e=>update({classes:Number(e.target.value)})}>{Array.from({length:8},(_,i)=>i+2).map(n=><option key={n} value={n}>{n} 级</option>)}</select></label><label>色带<select aria-label="矢量分级色带" value={settings.palette} onChange={e=>update({palette:e.target.value})}><option value="blues">蓝色渐变</option><option value="warm">暖色渐变</option><option value="viridis">青黄渐变</option></select></label><label>无数值颜色<input aria-label="矢量无数值颜色" type="color" value={settings.missing_color} onChange={e=>update({missing_color:e.target.value})}/></label><VectorLegend model={model}/>{error&&<p className="gs-error" role="alert">{error}</p>}</>}
 {!fields.length&&<p className="gs-muted">此图层没有数值字段。数值字符串、空值和布尔值不会自动转换。</p>}
 {settings&&VECTOR_PALETTES[settings.palette]&&<div className="gs-palette-preview" aria-label="矢量分级色带预览" style={{background:`linear-gradient(to right,${VECTOR_PALETTES[settings.palette].join(',')})`}}/>}
 {point&&<>{!settings&&<label>点颜色<input aria-label="矢量点颜色" type="color" value={value.point_color||value.color} onChange={e=>onChange({point_color:e.target.value})}/></label>}<label>点大小<input aria-label="矢量点大小" type="number" min="1" max="30" value={value.point_radius??5} onChange={e=>onChange({point_radius:Number(e.target.value)})}/></label></>}
 {line&&!settings&&<label>线颜色<input aria-label="矢量线颜色" type="color" value={value.line_color||value.outline} onChange={e=>onChange({line_color:e.target.value})}/></label>}
 {(polygon||point)&&<label>边界色<input aria-label="矢量边界色" type="color" value={value.outline} onChange={e=>onChange({outline:e.target.value})}/></label>}
 <OpacityControl kind="矢量" opacity={value.opacity} onChange={opacity=>onChange({opacity})}/>
 {(line||polygon||point)&&<label>线宽<input aria-label="矢量线宽" type="number" min="0" max="20" value={value.width} onChange={e=>onChange({width:Number(e.target.value)})}/></label>}
 </>;
}
