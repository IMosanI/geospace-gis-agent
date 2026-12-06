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

const defaultExtrusion={enabled:true,mode:'upward',height_mode:'constant',height:50,height_field:null,height_scale:1,base_mode:'constant',base:0,base_field:null,base_scale:1,use_scene_base:false,vertical_gradient:true};

export function VectorStyleEditor({geojson,geometryTypes,value,viewMode='2d',onChange}:{geojson:any;geometryTypes?:string[];value:any;viewMode?:'2d'|'3d';onChange:(patch:any)=>void}){
 const fields=useMemo(()=>numericVectorFields(geojson),[geojson]),settings=value.classification,extrusion=value.extrusion;
 const {point,line,polygon}=useMemo(()=>geometryKinds(geojson,geometryTypes),[geojson,geometryTypes]);
 let model:any=null,error='';try{model=graduatedModel(geojson,settings);}catch(e:any){error=e.message;}
 const update=(patch:any)=>onChange({classification:{...settings,...patch}});
 const updateExtrusion=(patch:any)=>onChange({extrusion:{...defaultExtrusion,...(extrusion||{}),...patch}});
 function mode(next:string){onChange({classification:next==='single'?null:{field:fields[0]?.name,method:'equal_interval',classes:5,palette:'blues',missing_color:'#8b929c'}});}
 function toggleExtrusion(enabled:boolean){
  if(!enabled){onChange({extrusion:extrusion?{...extrusion,enabled:false}:null});return;}
  const next:any={...defaultExtrusion,...(extrusion||{}),enabled:true};
  if(next.height_mode==='field'&&!next.height_field)next.height_field=fields[0]?.name||null;
  if(next.base_mode==='field'&&!next.base_field)next.base_field=fields[0]?.name||null;
  onChange({extrusion:next});
 }
 return <><label>显示方式<select aria-label="矢量显示方式" value={settings?'graduated':'single'} onChange={e=>mode(e.target.value)}><option value="single">单色</option><option value="graduated" disabled={!fields.length}>按数值字段分级</option></select></label>
 {!settings?(polygon&&<label>填充色<input aria-label="矢量填充色" type="color" value={value.color} onChange={e=>onChange({color:e.target.value})}/></label>):<><label>数值字段<select aria-label="矢量分级字段" value={settings.field} onChange={e=>update({field:e.target.value})}>{fields.map((field:any)=><option key={field.name} value={field.name}>{field.name} · {field.count} 个数值</option>)}</select></label><label>分级方法<select aria-label="矢量分级方法" value={settings.method} onChange={e=>update({method:e.target.value})}><option value="equal_interval">等间隔</option><option value="quantile">分位数</option></select></label><label>级数<select aria-label="矢量分级级数" value={settings.classes} onChange={e=>update({classes:Number(e.target.value)})}>{Array.from({length:8},(_,i)=>i+2).map(n=><option key={n} value={n}>{n} 级</option>)}</select></label><label>色带<select aria-label="矢量分级色带" value={settings.palette} onChange={e=>update({palette:e.target.value})}><option value="blues">蓝色渐变</option><option value="warm">暖色渐变</option><option value="viridis">青黄渐变</option></select></label><label>无数值颜色<input aria-label="矢量无数值颜色" type="color" value={settings.missing_color} onChange={e=>onChange({missing_color:e.target.value})}/></label><VectorLegend model={model}/>{error&&<p className="gs-error" role="alert">{error}</p>}</>}
 {!fields.length&&<p className="gs-muted">此图层没有数值字段。数值字符串、空值和布尔值不会自动转换。</p>}
 {settings&&VECTOR_PALETTES[settings.palette]&&<div className="gs-palette-preview" aria-label="矢量分级色带预览" style={{background:`linear-gradient(to right,${VECTOR_PALETTES[settings.palette].join(',')})`}}/>}
 {point&&<>{!settings&&<label>点颜色<input aria-label="矢量点颜色" type="color" value={value.point_color||value.color} onChange={e=>onChange({point_color:e.target.value})}/></label>}<label><span>点大小</span><span className="gs-style-unit"><input aria-label="矢量点大小" type="number" min="1" max="30" value={value.point_radius??5} onChange={e=>onChange({point_radius:Number(e.target.value)})}/><span>px</span></span></label></>}
 {line&&!settings&&<label>线颜色<input aria-label="矢量线颜色" type="color" value={value.line_color||value.outline} onChange={e=>onChange({line_color:e.target.value})}/></label>}
 {(polygon||point)&&<label>边界色<input aria-label="矢量边界色" type="color" value={value.outline} onChange={e=>onChange({outline:e.target.value})}/></label>}
 {(line||polygon||point)&&<label><span>线宽</span><span className="gs-style-unit"><input aria-label="矢量线宽" type="number" min="0" max="20" value={value.width} onChange={e=>onChange({width:Number(e.target.value)})}/><span>px</span></span></label>}
 <OpacityControl kind="矢量" opacity={value.opacity} onChange={opacity=>onChange({opacity})}/>
 <div className="gs-extrusion-section">
  <label className="gs-extrusion-toggle">
   <span>启用三维拉伸</span>
   <input type="checkbox" aria-label="启用三维拉伸" checked={Boolean(extrusion?.enabled)} onChange={e=>toggleExtrusion(e.target.checked)}/>
  </label>
  {Boolean(extrusion?.enabled)&&<>
   {viewMode!=='3d'&&<p className="gs-muted">在「地图设置 → 视图」切换至「三维地球」即可预览立体拉伸效果。</p>}
   <label>拉伸方式<select aria-label="拉伸方式" value={extrusion.mode||'upward'} onChange={e=>updateExtrusion({mode:e.target.value})}>
    <option value="upward">向上拉伸（相对底面）</option>
    <option value="to_top">拉伸至顶面高程</option>
    <option value="curtain">垂落锚定至基准面</option>
   </select></label>
   {extrusion.mode!=='curtain'&&<>
    <label>高度来源<select aria-label="拉伸高度来源" value={extrusion.height_mode||'constant'} onChange={e=>{
     const hm=e.target.value;
     updateExtrusion({height_mode:hm,...(hm==='field'?{height_field:extrusion.height_field||fields[0]?.name||null}:{})});
    }}>
     <option value="constant">固定数值 (m)</option>
     <option value="field" disabled={!fields.length}>按数值字段</option>
    </select></label>
    {(extrusion.height_mode||'constant')==='constant'
     ?<label><span>{extrusion.mode==='to_top'?'顶面高程':'拉伸高度'}</span><span className="gs-style-unit"><input aria-label="拉伸高度" type="number" min="0" max="100000" step="5" value={extrusion.height??50} onChange={e=>{if(e.target.value==='')return;const v=Number(e.target.value);if(Number.isFinite(v)&&v>=0&&v<=100000)updateExtrusion({height:v});}}/><span>m</span></span></label>
     :<>
      <label>高度字段<select aria-label="拉伸高度字段" value={extrusion.height_field||''} onChange={e=>updateExtrusion({height_field:e.target.value||null})}>{fields.map((field:any)=><option key={field.name} value={field.name}>{field.name}</option>)}</select></label>
      <label><span>高度缩放倍数</span><span className="gs-style-unit"><input aria-label="高度缩放倍数" type="number" min="0" max="10000" step="0.5" value={extrusion.height_scale??1} onChange={e=>{if(e.target.value==='')return;const v=Number(e.target.value);if(Number.isFinite(v)&&v>=0&&v<=10000)updateExtrusion({height_scale:v});}}/><span>×</span></span></label>
     </>}
   </>}
   <label>底面来源<select aria-label="拉伸底面来源" value={extrusion.base_mode||'constant'} onChange={e=>{
    const bm=e.target.value;
    updateExtrusion({base_mode:bm,...(bm==='field'?{base_field:extrusion.base_field||fields[0]?.name||null}:{})});
   }}>
    <option value="constant">固定高程 (m)</option>
    <option value="field" disabled={!fields.length}>按数值字段</option>
   </select></label>
   {(extrusion.base_mode||'constant')==='constant'
    ?<label><span>底面高程</span><span className="gs-style-unit"><input aria-label="拉伸底面高程" type="number" min="-12000" max="100000" step="5" value={extrusion.base??0} onChange={e=>{if(e.target.value==='')return;const v=Number(e.target.value);if(Number.isFinite(v)&&v>=-12000&&v<=100000)updateExtrusion({base:v});}}/><span>m</span></span></label>
    :<>
     <label>底面字段<select aria-label="拉伸底面字段" value={extrusion.base_field||''} onChange={e=>updateExtrusion({base_field:e.target.value||null})}>{fields.map((field:any)=><option key={field.name} value={field.name}>{field.name}</option>)}</select></label>
     <label><span>底面缩放倍数</span><span className="gs-style-unit"><input aria-label="底面缩放倍数" type="number" min="0" max="10000" step="0.5" value={extrusion.base_scale??1} onChange={e=>{if(e.target.value==='')return;const v=Number(e.target.value);if(Number.isFinite(v)&&v>=0&&v<=10000)updateExtrusion({base_scale:v});}}/><span>×</span></span></label>
    </>}
   <label className="gs-extrusion-toggle"><span>按场景基准面折算</span><input type="checkbox" aria-label="按场景基准面折算" checked={Boolean(extrusion.use_scene_base)} onChange={e=>updateExtrusion({use_scene_base:e.target.checked})}/></label>
   <label className="gs-extrusion-toggle"><span>立面垂直光照渐变</span><input type="checkbox" aria-label="垂直光照渐变" checked={extrusion.vertical_gradient!==false} onChange={e=>updateExtrusion({vertical_gradient:e.target.checked})}/></label>
  </>}
 </div>
 </>;
}
