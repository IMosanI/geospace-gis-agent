import { scientificSourcePatch } from "./rasterDefinitions";
import { useEffect,useState,useId } from 'react';
import { api } from '../lib/api';
import type { RasterDescriptor } from '../types';
import type { ParameterProps } from './parameterTypes';
import type { AnalysisDefinition } from './rasterDefinitions';
import { DataSourceField } from '../components/DataSourceField';
export function rasterParameters(definition:AnalysisDefinition){
 return function RasterParameters({draft,onPatch}:ParameterProps){
  const id=useId();const [rasters,setRasters]=useState<RasterDescriptor[]>([]);const [error,setError]=useState('');
  useEffect(()=>{let active=true;api.rasters().then(value=>{if(active)setRasters(value.rasters)}).catch(cause=>{if(active)setError(String(cause))});return()=>{active=false}},[]);
  const selected=rasters.find(item=>item.id===draft.rasterId);
  return <><label className="field-label" htmlFor={id}>栅格来源（必填）</label><select className="form-control" id={id} value={String(draft.rasterId||'')} onChange={event=>{const item=rasters.find(value=>value.id===event.target.value);onPatch(definition.id.startsWith('insar.')?scientificSourcePatch(event.target.value,item?.provenance,item?.role):{rasterId:event.target.value})}}><option value="">从资源目录选择</option>{rasters.map(item=><option key={item.id} value={item.id}>{item.name} · {item.width}×{item.height} / {item.count}波段</option>)}</select><p className="muted">从“项目→遥感与栅格资源”上传GeoTIFF或加载合成验算样例。各波段校准为 raw×scale+offset；不自动猜测产品语义。</p>{error&&<p role="alert">{error}</p>}{selected&&<p className="source-metadata">{selected.crs} · {selected.role}<br />{selected.bands.map(band=>band.index+': '+band.name).join(' / ')}</p>}{definition.fields.map(field=><div key={field.key}><label className="field-label" htmlFor={id+'-'+field.key}>{field.label}</label>{field.type==='select'?<select className="form-control" id={id+'-'+field.key} value={String(draft[field.key]??field.value)} onChange={event=>onPatch({[field.key]:event.target.value})}><option value="">请核对并选择</option>{field.options?.map(value=><option key={value}>{value}</option>)}</select>:<input className="form-control" id={id+'-'+field.key} type={field.type==='number'?'number':'text'} step="any" value={String(draft[field.key]??field.value)} onChange={event=>onPatch({[field.key]:event.target.value})}/>}</div>)}{definition.id.startsWith('insar.')&&<p className="muted">结果按正值朝向传感器、mm或mm/year归一。必须核对原始单位、方向和参考信息；LOS不直接解释为垂直抬升/沉降。</p>}</>;
 };
}
export function MapParameters({draft,datasets,onPatch}:ParameterProps){
 const id=useId();return <><label className="field-label">制图来源</label><select className="form-control" value={String(draft.sourceMode)} onChange={event=>onPatch({sourceMode:event.target.value})}><option value="dataset">目录数据</option><option value="artifact">已保存矢量产物</option></select>{draft.sourceMode==='artifact'?<><label className="field-label" htmlFor={id}>矢量产物ID</label><input id={id} className="form-control" value={String(draft.artifactId)} onChange={event=>onPatch({artifactId:event.target.value})}/></>:<DataSourceField label="制图矢量数据" value={draft.sourceId} datasets={datasets} onChange={sourceId=>onPatch({sourceId})}/>} {['title','legend','color'].map(key=><div key={key}><label className="field-label" htmlFor={id+key}>{{title:'地图标题',legend:'图例名称',color:'要素颜色 / #RRGGBB'}[key]}</label><input id={id+key} className="form-control" value={String(draft[key])} onChange={event=>onPatch({[key]:event.target.value})}/></div>)}<p className="muted">输出独立SVG，包括坐标网格、北箭头、图例、近似比例尺和数据来源；可保存或打印。</p></>;
}
