import { useFloatingWindow } from "./useFloatingWindow";
import React,{useEffect,useRef,useState} from 'react';
import type {Project,Content} from './api';
import {api} from './api';
import {compatibleQgisLayers,qgisPayload,validateQgisForm} from './qgisForm.mjs';
import {rasterGridBounds} from './rasterGridForm.mjs';
const names:Record<string,string>={INPUT:'输入图层',REFERENCE_LAYER:'参考栅格',EXTENT:'目标范围',OVERLAY:'叠加区域',LAYERS:'输入图层组',FIELD:'属性字段',DISTANCE:'距离（米）',DISSOLVE:'融合结果',ALL_PARTS:'为每个组成部分创建结果',SEGMENTS:'圆弧分段数',TARGET_CRS:'目标坐标系',CRS:'结果坐标系',BAND:'波段',Z_FACTOR:'高程比例系数'};
export function QgisRunDialog({algorithmId,project,contents,initialLayerId,onClose,onAccepted}:{algorithmId:string;project:Project;contents:Record<string,Content>;initialLayerId?:string;onClose:()=>void;onAccepted:()=>void}) {
  const floatingRef=useRef<HTMLElement>(null), headerProps=useFloatingWindow(floatingRef);
 const [help,setHelp]=useState<any>(null),[values,setValues]=useState<Record<string,any>>({}),[selected,setSelected]=useState<Record<string,any>>({}),[output,setOutput]=useState(''),[crs,setCrs]=useState(''),[name,setName]=useState('QGIS 分析结果'),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [position]=useState({x:24,y:52}),epoch=useRef(0),submission=useRef<AbortController|null>(null),attempt=useRef<{fingerprint:string;key:string}|null>(null);
 useEffect(()=>{
  const token=++epoch.current,abort=new AbortController();setHelp(null);setError('');setValues({});setSelected({});setBusy(false);setCrs('');
  api('GET','/v1/providers/qgis/algorithms/'+algorithmId,undefined,abort.signal).then(h=>{
   if(abort.signal.aborted||epoch.current!==token)return;
   const contract=h.geospace_execution, v:Record<string,any>={}, s:Record<string,any>={};
   for(const [key,node] of Object.entries(contract?.parameters||{}) as any) {
    if(node.kind==='resource') {const choices=compatibleQgisLayers(node,project.layers,contents),layer=choices.find((l:any)=>l.id===initialLayerId)||choices[0];if(layer&&!node.optional)s[key]=node.resource_kind==='multiple'?[layer.id]:layer.id;}
    else if(node.kind!=='unsupported'&&node.default!==undefined&&node.default!==null)v[key]=node.multiple&&!Array.isArray(node.default)?[node.default]:node.default;
   }
   setHelp(h);setValues(v);setSelected(s);setOutput(contract?.outputs?.OUTPUT?'OUTPUT':Object.keys(contract?.outputs||{})[0]||'');setName(h.algorithm_details?.name+'结果');
  }).catch(e=>{if(!abort.signal.aborted&&epoch.current===token)setError(e.message);});
  return()=>{abort.abort();submission.current?.abort();};
 },[algorithmId,project.id]);
 const contract=help?.geospace_execution;
 const validation=contract?validateQgisForm(contract,selected,values,output,crs,project,contents):'正在读取参数…';
 function choose(key:string,value:any){setSelected(prior=>({...prior,[key]:value}));setValues(prior=>{const next={...prior};for(const [field,node] of Object.entries(contract.parameters) as any)if(node.parent===key)delete next[field];if(key==='REFERENCE_LAYER')delete next.EXTENT;return next;});}
 function change(key:string,value:any){setValues(prior=>{const next={...prior};if(value===undefined)delete next[key];else next[key]=value;if(key==='CRS'&&prior[key]!==value)delete next.EXTENT;return next;});}
 function field(key:string,node:any) {
  const label=(names[key]||node.label)+(node.kind==='distance'&&!names[key]?'（米）':''),parent=project.layers.find(l=>l.id===selected[node.parent]),descriptor=parent?contents[parent.id]?.descriptor:null;
  let control:any;
  if(node.kind==='resource') {
   const choices=compatibleQgisLayers(node,project.layers,contents);
   control=node.resource_kind==='multiple'?<div className="gs-qgis-multi">{choices.map((l:any)=><label key={l.id}><input disabled={busy} type="checkbox" checked={(selected[key]||[]).includes(l.id)} onChange={e=>choose(key,e.target.checked?[...(selected[key]||[]),l.id]:(selected[key]||[]).filter((id:string)=>id!==l.id))}/>{l.name}</label>)}</div>:<select disabled={busy} value={selected[key]||''} onChange={e=>choose(key,e.target.value||undefined)}><option value="">选择工程图层</option>{choices.map((l:any)=><option key={l.id} value={l.id}>{l.name}</option>)}</select>;
  } else if(node.kind==='unsupported')return <p key={key} className="gs-muted">{label}：此参数类型尚未接入，保持未设置。</p>;
  else if(node.kind==='extent'){
   const reference=project.layers.find(l=>l.id===selected.REFERENCE_LAYER),raster=reference?contents[reference.id]?.descriptor:null,bounds=rasterGridBounds(raster);
   return <fieldset key={key} className="gs-raster-grid"><legend>{label}</legend><label><input type="checkbox" aria-label="指定QGIS目标范围" disabled={busy} checked={values[key]!==undefined} onChange={e=>change(key,e.target.checked?(!values.CRS||values.CRS===raster?.crs)&&bounds?[...bounds]:['','','','']:undefined)}/>限定输出范围</label>{values[key]!==undefined&&<div className="gs-raster-grid-bounds">{['西','南','东','北'].map((direction,index)=><label key={direction}><span>{direction}</span><input aria-label={'QGIS目标范围'+direction} disabled={busy} type="number" step="any" value={values[key][index]} onChange={e=>{const bounds=[...values[key]];bounds[index]=e.target.value===''?'':Number(e.target.value);change(key,bounds);}}/></label>)}</div>}<small>使用结果坐标系单位；未指定结果坐标系时使用参考栅格坐标系。未限定范围时，QGIS 仅复用网格对齐规则，输出范围仍由算法决定。</small></fieldset>;
  }
  else if(node.kind==='boolean')control=<input type="checkbox" disabled={busy} checked={Boolean(values[key])} onChange={e=>change(key,e.target.checked)}/>;
  else if(node.kind==='enum'||node.kind==='field') {
   const choices=node.kind==='enum'?node.options.map((text:string,index:number)=>({value:node.static_strings?text:index,label:text})): (descriptor?.fields||[]).map((f:any)=>({value:f.name,label:f.name===''?'（空字段名）':f.name}));
   const decode=(text:string)=>node.kind==='enum'&&!node.static_strings?Number(text.slice(2)):text.slice(2);
   control=node.multiple?<select multiple disabled={busy} value={(values[key]||[]).map((v:any)=>'v:'+v)} onChange={e=>{const next=Array.from(e.target.selectedOptions,o=>decode(o.value));change(key,next.length||!node.optional?next:undefined);}}>{choices.map((c:any)=><option key={String(c.value)} value={'v:'+c.value}>{c.label}</option>)}</select>:<select disabled={busy} value={values[key]===undefined?'':'v:'+values[key]} onChange={e=>change(key,e.target.value===''?undefined:decode(e.target.value))}><option value="">请选择</option>{choices.map((c:any)=><option key={String(c.value)} value={'v:'+c.value}>{c.label}</option>)}</select>;
  } else if(node.kind==='band')control=<select disabled={busy} value={values[key]??''} onChange={e=>change(key,e.target.value?Number(e.target.value):undefined)}><option value="">请选择波段</option>{Array.from({length:descriptor?.count||0},(_,i)=><option value={i+1} key={i}>{i+1} · {descriptor?.bands?.[i]?.name}</option>)}</select>;
  else control=<input disabled={busy} type={['number','distance'].includes(node.kind)?'number':'text'} step={node.integer?1:'any'} min={node.minimum??undefined} max={node.maximum??undefined} value={values[key]??''} onChange={e=>change(key,e.target.value===''?undefined:['number','distance'].includes(node.kind)?Number(e.target.value):e.target.value)}/>;
  return <div key={key} className="gs-map-field"><label><span>{label}{!node.optional?' *':''}</span>{control}</label>{node.help&&<p className="gs-map-help">{node.help}</p>}</div>;
 }
 async function run(){if(busy||validation)return;const abort=new AbortController();submission.current=abort;const token=epoch.current;setBusy(true);setError('');try{const body=qgisPayload(algorithmId,selected,values,output,crs,{...project,layers:project.layers.map(l=>({...l,__qgisKind:contents[l.id]?.kind}))});const fingerprint=JSON.stringify({project:project.id,input:body,name:name.trim()});if(attempt.current?.fingerprint!==fingerprint)attempt.current={fingerprint,key:crypto.randomUUID()};await api('POST','/v1/projects/'+project.id+'/tasks',{request_key:attempt.current.key,tool_id:'qgis.run',implementation_id:'qgis',input:body,output_name:name.trim()},abort.signal);if(!abort.signal.aborted&&epoch.current===token){attempt.current=null;onAccepted();}}catch(e:any){if(!abort.signal.aborted&&epoch.current===token)setError(e.message);}finally{if(epoch.current===token)setBusy(false);}}
 return <section ref={floatingRef} className="gs-tool gs-cartography" role="dialog" aria-label="QGIS算法参数" style={{left:position.x,top:position.y}}><header {...headerProps}><span>{help?.algorithm_details?.name||'QGIS 算法'}</span><button onClick={onClose} aria-label="关闭QGIS参数窗口">×</button></header><p className="gs-description">{help?.algorithm_details?.short_description||'读取实际安装算法的参数…'}</p><div className="gs-tool-fields">{contract&&!contract.supported?<p className="gs-error">{contract.reasons.join('；')}</p>:contract&&<><details open className="gs-map-group"><summary>输入与常用参数</summary>{Object.entries(contract.parameters).sort((a:any,b:any)=>Number(b[1].kind==='resource')-Number(a[1].kind==='resource')).filter(([,n]:any)=>!n.advanced).map(([k,n])=>field(k,n))}</details><details className="gs-map-group"><summary>高级参数</summary>{Object.entries(contract.parameters).filter(([,n]:any)=>n.advanced).map(([k,n])=>field(k,n))}</details><label><span>计算坐标系（可选）</span><input disabled={busy} value={crs} onChange={e=>setCrs(e.target.value)} placeholder="例如 EPSG:32648"/></label><p className="gs-map-help">{algorithmId==='native:alignsingleraster'?'对齐栅格保留各输入的真实坐标系，目标坐标系由参考栅格或“结果坐标系”确定；需要相同行列数时请限定目标范围。':'矢量留空时使用所在区域 UTM，距离采用投影平面的米单位；其他栅格算法要求输入坐标系一致。'}</p><label><span>保存成果</span><select disabled={busy} value={output} onChange={e=>setOutput(e.target.value)}>{Object.entries(contract.outputs).map(([key,item]:any)=><option key={key} value={key}>{item.label}</option>)}</select></label><label><span>结果名称</span><input value={name} disabled={busy} onChange={e=>setName(e.target.value)}/></label></>}</div>{validation&&<p className="gs-error" role="status">{validation}</p>}{error&&<p className="gs-error" role="alert">{error}</p>}<footer><span>成果将加入当前工程</span><button className="gs-primary" disabled={busy||Boolean(validation)||!name.trim()} onClick={run}>{busy?'正在提交…':'运行算法'}</button></footer></section>;
}
