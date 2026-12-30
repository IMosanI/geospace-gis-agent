import React,{createContext,useContext,useEffect,useId,useRef,useState} from 'react';
import {api} from './api';
import {mapPreviewBytes} from './mapPreview.mjs';
import {activeState,canSampleReport,deepLink,hasReport,kinds,normalizedCard,receiptTask,reportSample,states,validId} from './assistantPresentation.mjs';

type Card=NonNullable<ReturnType<typeof normalizedCard>>;
type Open=(projectId:string,taskId:string,action:string)=>void;
type Scope={projectId:string;visible:boolean;chat:boolean;open?:Open};
const Studio=createContext<Scope|null>(null);
export const useAssistantStudio=()=>useContext(Studio);
const label:Record<string,string>={group:'分组',class:'等级',category:'类别',label:'名称',class_value:'类别值',zone_value:'分区值',count:'有效值数',feature_count:'要素数',area_km2:'面积 (km²)',area_m2:'面积 (m²)',share_pct:'占比 (%)',percentage:'占比 (%)',mean:'均值',sum:'总和',point_count:'点数',pixel_count:'像元数',min:'最小值',max:'最大值',std:'标准差',value:'数值',metric:'指标'};
const nf=new Intl.NumberFormat('zh-CN',{maximumSignificantDigits:8});
const kpiFmt=new Intl.NumberFormat('zh-CN',{maximumSignificantDigits:6});
const kpi=(v:unknown)=>typeof v==='number'&&!Number.isInteger(v)?kpiFmt.format(v):display(v);
const display=(v:unknown)=>typeof v==='number'?nf.format(v):v==null?'—':String(v);
const glyph:Record<string,React.ReactNode>={
 task:<><path d="M6 6h12M6 12h8M6 18h10"/><circle cx="3" cy="6" r=".5"/><circle cx="3" cy="12" r=".5"/><circle cx="3" cy="18" r=".5"/></>,
 vector:<><path d="m3 8 9-5 9 5-9 5zM3 12l9 5 9-5M3 16l9 5 9-5"/></>,
 raster:<><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 10h18M3 15h18M10 3v18M15 3v18"/></>,
 map:<><path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3zM9 3v15m6-12v15"/></>,
 report:<><path d="M4 3v17h17M8 16v-5m5 5V6m5 10V9"/></>,
 document:<><path d="M5 3h10l4 4v14H5zM14 3v6h5M8 13h8m-8 4h6"/></>,
 chat:<><path d="M4 4h16v12H9l-5 4zM8 8h8m-8 4h5"/></>,
};
function Icon({kind}:{kind:string}){return <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">{glyph[kind]||glyph.task}</svg>;}
const textState=(status:string)=>(states as Record<string,string>)[status];
const textKind=(kind:string)=>(kinds as Record<string,string>)[kind];
function useCatalog(projectId:string,taskId:string|undefined,enabled:boolean,revision:number){
  const path=validId(projectId)&&(!taskId||validId(taskId))?'/v1/projects/'+projectId+'/assistant-results'+(taskId?'/'+taskId:''):'';
  type Load={path:string;cards:Card[]|null;truncated:boolean;error:string};
  const [state,setState]=useState<Load>({path:'',cards:null,truncated:false,error:''});
  useEffect(()=>{
    if(!enabled||!path)return;
    const abort=new AbortController();let timer:ReturnType<typeof setTimeout>|undefined,pending=false;
    // One outstanding request per view, no offscreen timers or stale completion after a switch.
    const load=async()=>{
      if(abort.signal.aborted||pending||document.hidden)return;
      pending=true;clearTimeout(timer);
      try{
        const v=await api('GET',path,undefined,abort.signal,15000);
        if(abort.signal.aborted)return;
        if(v?.project_id!==projectId||(taskId?v.result?.task_id!==taskId:!Array.isArray(v.results)))throw new Error('成果与当前工程不匹配，未显示内容。');
        const cards:Card[]=(taskId?[v.result]:v.results.slice(0,40)).map((raw:unknown)=>normalizedCard(raw,projectId)).filter(Boolean);
        if(taskId&&!cards.length)throw new Error('无法识别这条任务记录。');
        setState({path,cards,truncated:!taskId&&v.truncated===true,error:''});
        if(cards.some(card=>activeState(card.status)))timer=setTimeout(load,3000);
        else if(!taskId)timer=setTimeout(load,12000); // visible shelf can discover tasks from other clients
      }catch(e:any){if(!abort.signal.aborted)setState({path,cards:null,truncated:false,error:e?.status===404?'这条任务或成果目录已不可用，请在当前工程的任务记录中核对。':e?.message||'读取成果失败。'});}
      finally{pending=false;}
    };
    void load();document.addEventListener('visibilitychange',load);
    return()=>{abort.abort();clearTimeout(timer);document.removeEventListener('visibilitychange',load);};
  },[path,projectId,taskId,enabled,revision]);
  return state.path===path?state:{path,cards:null,truncated:false,error:''};
}
function CardLink({scope,card,action,children}:{scope:Scope;card:Card;action:string;children:React.ReactNode}){
  const href=deepLink(scope.projectId,card.taskId,action);
  if(!href)return null;
  if(scope.open)return <button type="button" onClick={()=>scope.open?.(scope.projectId,card.taskId,action)}>{children}</button>;
  return <a target="_blank" rel="noopener noreferrer" href={href} title="在完整工作台中打开">{children} ↗</a>;
}
function MapThumb({card}:{card:Card}){
  const [state,set]=useState({url:'',error:''});
  useEffect(()=>{
    const ac=new AbortController();let url='';set({url:'',error:''});
    if(card.previewPath)void api('GET',card.previewPath,undefined,ac.signal,20000).then(reply=>{
      if(ac.signal.aborted)return;
      const bytes=mapPreviewBytes(reply);
      url=URL.createObjectURL(new Blob([bytes],{type:'image/png'}));set({url,error:''});
    }).catch(error=>{if(!ac.signal.aborted)set({url:'',error:error.message||'无法读取预览'});});
    return()=>{ac.abort();if(url)URL.revokeObjectURL(url);};
  },[card.previewPath]);
  return state.error?<p role="alert">{state.error}</p>:state.url?<figure className="gs-ai-map"><img src={state.url} alt={card.name+' · 已生成专题图缩略图'} onError={()=>set({url:'',error:'预览图无法显示，请打开完整成果。'})}/><figcaption>已生成的地图文件 · PNG 预览</figcaption></figure>:<p role="status">正在读取地图预览…</p>;
}
function ReportSample({card}:{card:Card}){
  const [s,set]=useState<{data:any;error:string;ready:boolean}>({data:null,error:'',ready:false});
  useEffect(()=>{
    const ac=new AbortController();set({data:null,error:'',ready:false});
    // Never fetch a full artifact, geometry, or arbitrary database rows to fill a small preview.
    if(card.tablePreview){set({data:card.tablePreview,error:'',ready:true});return()=>ac.abort();}
    if(card.artifactId)void api('GET','/v1/projects/'+card.projectId+'/assistant-results/'+card.taskId,undefined,ac.signal,15000).then(v=>{
      if(ac.signal.aborted)return;
      if(v?.project_id!==card.projectId||v.result?.task_id!==card.taskId||v.result?.artifact_id!==card.artifactId)throw new Error('成果记录已变化，请刷新后再打开。');
      set({data:reportSample(v.result.table_preview),error:'',ready:true});
    }).catch(e=>{if(!ac.signal.aborted)set({data:null,error:e.message||'无法读取统计报告',ready:true});});
    return()=>ac.abort();
  },[card.projectId,card.taskId,card.artifactId]);
  if(s.error)return <p role="alert">{s.error}</p>;
  if(!s.ready)return <p role="status">正在读取统计表…</p>;
  const r=s.data;if(!r||!r.rows.length)return <p>{r?'报告没有数据行。':'此成果未附分组统计表，可打开完整任务查看。'}</p>;
  const max=Math.max(0,...r.points.map((p:any)=>p.value)),title=label[r.metric]||r.metric;
  return <div className="gs-ai-sample"><div className="gs-ai-table-wrap" tabIndex={0} aria-label="可横向滚动的统计表"><table><caption>统计预览 · {r.total} 行中的前 {r.rows.length} 行{r.columnCount>r.columns.length?'，展示 '+r.columns.length+' 列':''}</caption><thead><tr>{r.columns.map((k:string)=><th scope="col" key={k}>{label[k]||k}</th>)}</tr></thead><tbody>{r.rows.map((row:any,i:number)=><tr key={i}>{r.columns.map((k:string)=><td key={k}>{display(row[k])}</td>)}</tr>)}</tbody></table></div>
    {r.points.length>1&&<figure className="gs-ai-bars"><figcaption>{title} · 上表分组对比</figcaption><ul>{r.points.map((p:any,i:number)=><li key={i}><span>{p.label}</span><i aria-hidden="true"><b style={{width:(max?100*p.value/max:0)+'%'}}/></i><strong>{display(p.value)}</strong></li>)}</ul></figure>}</div>;
}
function ResultCard({card,scope}:{card:Card;scope:Scope}){
  const [peek,setPeek]=useState(false),previewId=useId();
  const isMap=card.kind==='map'&&!!card.previewPath,report=hasReport(card),sample=canSampleReport(card);
  return <article className="gs-ai-result" data-kind={card.kind} data-task-id={card.taskId}>
    <div className="gs-ai-card-head"><span className="gs-ai-glyph"><Icon kind={card.kind}/></span><div><small>{textKind(card.kind)}</small><h4>{card.name}</h4></div><span className="gs-ai-state" data-state={card.status}>{textState(card.status)}</span></div>
    {card.metrics.length>0&&<dl className="gs-ai-kpis">{card.metrics.map((m:any,i:number)=><div key={i}><dt>{m.label}</dt><dd title={String(m.value)+(m.unit?' '+m.unit:'')}><span>{kpi(m.value)}</span>{m.unit&&<small> {m.unit}</small>}</dd></div>)}</dl>}
    {activeState(card.status)&&<p className="gs-ai-caption">此任务尚未产生可展示的最终成果。</p>}
    {(isMap||sample)&&<><button type="button" className="gs-ai-disclose" aria-expanded={peek} aria-controls={previewId} onClick={()=>setPeek(v=>!v)}>{peek?'收起':isMap?'预览专题图':'查看统计表与图表'} <span aria-hidden="true">{peek?'−':'＋'}</span></button><div id={previewId} hidden={!peek}>{peek&&(isMap?<MapThumb card={card}/>:<ReportSample card={card}/>)}</div></>}
    <footer>{card.layerId&&<CardLink scope={scope} card={card} action="layer">显示并定位图层</CardLink>}{card.kind==='map'&&card.artifactId&&<CardLink scope={scope} card={card} action="map">打开地图成果</CardLink>}{report&&<CardLink scope={scope} card={card} action="report">打开完整报告</CardLink>}<CardLink scope={scope} card={card} action={card.status==='failed'?'diagnostic':'task'}>{card.status==='failed'?'查看失败诊断':'任务记录'}</CardLink></footer>
  </article>;
}
function BoundReceipt({refTask,latest}:{refTask:NonNullable<ReturnType<typeof receiptTask>>;latest:boolean}){
  const scope=useAssistantStudio()!, [expanded,setExpanded]=useState<boolean|null>(null),[retry,setRetry]=useState(0);
  const open=expanded??latest;
  const load=useCatalog(scope.projectId,refTask.taskId,scope.visible&&scope.chat&&open,retry);
  return <div className="gs-ai-receipt"><button type="button" className="gs-ai-disclose" aria-expanded={open} onClick={()=>setExpanded(!open)}>关联的 GIS 任务 <span aria-hidden="true">{open?'−':'＋'}</span></button>{open&&(load.error?<div><p role="alert">{load.error}</p><button type="button" onClick={()=>setRetry(n=>n+1)}>重新核对</button></div>:load.cards?.[0]?<ResultCard card={load.cards[0]} scope={scope}/>:<p role="status">正在核对当前工程的任务状态…</p>)}</div>;
}
function SpatialSummary({raw,projectId}:{raw:string;projectId:string}){
 const [preview,setPreview]=useState('');
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const job=useRef<AbortController>();
 useEffect(()=>()=>job.current?.abort(),[]);
 let value;
 try{value=JSON.parse(raw)}catch{return null}
 if(!projectId||value?.project_id!==projectId||!value.metrics)return null;
 const fields:Record<string,[string,number]>={baseline_m2:['基线面积 (ha)',10000],flooded_m2:['淹没面积 (ha)',10000],added_m2:['新增面积 (ha)',10000],visible_m2:['可见面积 (ha)',10000],blocked_m2:['遮挡面积 (ha)',10000],cut_m3:['挖方 (m³)',1],fill_m3:['填方 (m³)',1],clearance:['最小净空 (m)',1]};
 const rows=Object.entries(fields).filter(([key])=>Number.isFinite(value.metrics[key]));
 const {layer_id,metrics,parameters}=value;
 async function view(){
   if(preview){setPreview('');return}
   const ctrl=new AbortController();job.current=ctrl;setBusy(true);setError('');
   try{
     const response=await api('POST','/v1/projects/'+projectId+'/layers/'+layer_id+'/scene-analysis',{...parameters,resource_version:metrics.resource_version},ctrl.signal);
     if(response.added_m2!==metrics.added_m2||response.flooded_m2!==metrics.flooded_m2)throw Error('计算结果已有变化，请重新分析。');
     setPreview(response.png);
   }catch(e:any){if(!ctrl.signal.aborted)setError(e.message)}finally{if(!ctrl.signal.aborted)setBusy(false)}
 }
 return rows.length?<><div className="ga-summary">{rows.map(([key,[title,factor]])=><div key={key}>{title}<strong>{nf.format(value.metrics[key]/factor)}</strong></div>)}</div>
 {validId(layer_id)&&metrics.grid_crs==='EPSG:6933'&&metrics.resource_version&&parameters?.mode==='flood'&&<>
  <button type="button" disabled={busy} onClick={view}>{busy?'载入中…':preview?'收起差异图':'查看淹没差异图'}</button>
  {preview&&<figure className="ga-inline"><img onLoad={e=>e.currentTarget.closest('.gs-ai-tool')?.scrollIntoView({block:'nearest'})} src={'data:image/png;base64,'+preview} alt="淹没基线和新增范围"/><figcaption>蓝色为基线，青色为新增区域 · 等面积采样网格 · 仅供初筛</figcaption></figure>}
  {error&&<p role="alert">{error}</p>}</>}</>:null;
}
function StudyReceipt({raw,projectId}:{raw:string;projectId:string}){
 const [images,show]=useState<string[]>([]);
 const [position,move]=useState(50),[diff,toggle]=useState(true);
 const [busy,wait]=useState(false),[error,fail]=useState('');
 const job=useRef<AbortController>();
 useEffect(()=>()=>job.current?.abort(),[]);
 let v;
 try{v=JSON.parse(raw)}catch{return null}
 if(!projectId||v?.project_id!==projectId||!v.versions||!v.parameters)return null;
 const m=v.metrics;
 if(!m)return <p>{v.layers?.length} 个图层 · {v.issues?.join(' · ')||'预检通过'}</p>;
 async function open(){
  if(images.length){show([]);return}
  const ctrl=new AbortController();job.current=ctrl;wait(true);fail('');
  try{
   const r=await api('POST','/v1/projects/'+projectId+'/spatial-study',{...v.parameters,versions:v.versions,action:'compare'},ctrl.signal);
   if(Object.keys(m).some(k=>m[k]!==r.metrics[k]))throw Error('统计已变化，请重新分析。');
   show(r.images)
  }catch(e:any){if(!ctrl.signal.aborted)fail(e.message)}finally{wait(false)}
 }
 const picture=(i:number)=><img alt={['输入 A','输入 B','差异图'][i]} src={'data:image/png;base64,'+images[i]}/>;
 return <>
 <div className="ga-summary"><div>共同有效像元<strong>{nf.format(m.valid)}</strong></div><div>变化像元<strong>{nf.format(m.changed)}</strong></div><div>变化比例<strong>{Number(m.changed_pct).toFixed(2)}%</strong></div></div>
 <button disabled={busy} onClick={open}>{busy?'核验中…':images.length?'收起空间画布':'展开空间画布'}</button>
 {error&&<p role="alert">{error}</p>}
 {!!images.length&&<>
 <button onClick={()=>toggle(!diff)}>{diff?'卷帘对比':'查看变化'}</button>
 <div className="ga-scroll"><div className="ga-image" style={{width:420,maxWidth:'100%',aspectRatio:v.grid.width+'/'+v.grid.height}}>
 {picture(diff?2:1)}{!diff&&<div style={{clipPath:'inset(0 '+(100-position)+'% 0 0)'}}>{picture(0)}</div>}</div></div>
 {!diff&&<input type="range" style={{width:'100%'}} aria-label="卷帘位置" value={position} onChange={e=>move(+e.target.value)}/>}
 <small>{diff?(v.parameters.mode==='classes'?'橙色为类别变化':'橙色增加，蓝色减少')+'，灰色不变':'左 A，右 B'} · {v.grid.native?v.grid.crs+" 原始网格统计，图像为缩略图":"EPSG:6933 采样网格"}</small></>}
 </>
}
function PlateReceipt({raw,projectId}:{raw:string;projectId:string}){
 let record;
 try{record=JSON.parse(raw)}catch{return null}
 if(!projectId||record?.project_id!==projectId||!record.recipe?.versions||!Array.isArray(record.caption))return null;
 return <><p>{record.caption.join(' · ')}</p><button onClick={()=>window.dispatchEvent(new CustomEvent('geospace-plate',{detail:record}))}>打开图版并编辑</button></>
}
function PublicVectorReceipt({raw,projectId}:{raw:string;projectId:string}){
  let data;
  try{data=JSON.parse(raw)}catch{return null}
  if(!projectId||data?.project_id!==projectId)return null;
  const info=data.descriptor||data;
  const summary=data.places?'匹配到 '+data.places.length+' 个行政区':
    (data.layer_id?'已加入工程 · ':'预览 · ')+info.name+' · '+info.feature_count+' 个要素';
  return <p>{summary}<br/><small><a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap contributors · ODbL</a>　{info.provenance?.note}</small></p>;
}
export function AssistantReceipt({message,latest=false}:{message:any;latest?:boolean}){
  const scope=useAssistantStudio(),refTask=scope&&receiptTask(message,scope.projectId);
  const names:Record<string,string>={gis_vector:'获取公开矢量数据',gis_publication:'论文图版',gis_inspect:'GIS 数据预检',gis_spatial_diff:'空间差异分析',gis_scene_analysis:'地形分析',gis_map_plan:'地图操作方案',gis_run:'执行空间分析',gis_task:'查询任务记录',gis_result:'读取分析成果',gis_context:'读取工程信息',gis_tools:'查找分析工具',gis_pipeline:'执行分析流程',gis_model:'处理分析模型',gis_ask_user:'核对分析参数'};
  const raw=typeof message.result==='string'?message.result:'';
  return <section className="gs-ai-tool" aria-label="工具回执"><header><span className="gs-ai-toolmark" aria-hidden="true">◇</span><strong>{names[message.name]||message.name}</strong><small>{message.status==='running'?'调用中':message.status==='failed'?'调用失败':'工具已返回'}</small></header>
    {message.status==='done'&&message.name==='gis_vector'&&<PublicVectorReceipt raw={raw} projectId={scope?.projectId||''}/>}
    {message.status==='done'&&message.name==='gis_publication'&&<PlateReceipt raw={raw} projectId={scope?.projectId||''}/>}
    {message.status==='done'&&message.name==='gis_scene_analysis'&&<SpatialSummary raw={raw} projectId={scope?.projectId||''}/>}
    {message.status==='done'&&['gis_inspect','gis_spatial_diff'].includes(message.name)&&<StudyReceipt raw={raw} projectId={scope?.projectId||''}/>}
    {refTask&&<BoundReceipt key={refTask.taskId} refTask={refTask} latest={latest}/>}
    {raw&&<details className="gs-ai-source"><summary>查看原始回执</summary><pre>{raw.slice(0,16000)}{raw.length>16000?'\n…（仅显示前 16,000 字符）':''}</pre></details>}
  </section>;
}
const filters=[['all','全部'],['map','地图'],['layer','图层'],['report','报告'],['attention','待处理']];
function Shelf({scope,active}:{scope:Scope;active:boolean}){
  const [retry,setRetry]=useState(0),[filter,setFilter]=useState('all'),[count,setCount]=useState(6);
  const load=useCatalog(scope.projectId,undefined,active&&scope.visible,retry);
  const cards=load.cards||[];
  const filtered=cards.filter(c=>filter==='all'||c.kind===filter||(filter==='layer'&&['vector','raster'].includes(c.kind))||(filter==='attention'&&(activeState(c.status)||c.status==='failed')));
  return <div className="gs-ai-shelf" aria-label="项目成果目录"><header className="gs-ai-section-title"><div><h3>成果展板</h3><p>来自本工程的任务记录，不限于本次对话。</p></div><button type="button" onClick={()=>setRetry(v=>v+1)} aria-label="刷新项目成果">刷新</button></header>
    {load.error?<div className="gs-ai-empty" role="alert"><strong>暂时无法读取成果</strong><p>{load.error}</p><button onClick={()=>setRetry(v=>v+1)}>重试</button></div>:!load.cards?<p role="status">正在读取工程成果…</p>:!cards.length?<div className="gs-ai-empty"><Icon kind="vector"/><h4>还没有分析成果</h4><p>在地图上运行一次分析或专题制图，结果会保存在这里。查看成果不需要配置模型。</p></div>:<>
      <div className="gs-ai-filters" role="group" aria-label="成果类型筛选">{filters.map(([k,v])=><button type="button" key={k} aria-pressed={filter===k} onClick={()=>{setFilter(k);setCount(6);}}>{v}</button>)}</div>
      <p className="gs-ai-caption" role="status">{load.truncated?'最近 '+cards.length+' 项':'共 '+cards.length+' 项'}{filter==='all'?'任务':'任务中有 '+filtered.length+' 项符合筛选'}</p>
      {!filtered.length&&<div className="gs-ai-empty"><strong>没有符合筛选的成果</strong><p>试试其他类型，或选择“全部”。</p></div>}
      {filtered.slice(0,count).map(card=><ResultCard key={card.taskId+':'+(card.artifactId||'')} card={card} scope={scope}/>)}
      {filtered.length>count&&<button onClick={()=>setCount(v=>v+6)}>显示更多成果（余 {filtered.length-count} 项）</button>}</>}
  </div>;
}
export function AssistantStudio({project,activeLayer,selectionCount,visible=true,onOpen,children}:{project:any;activeLayer?:string;selectionCount?:number;visible?:boolean;onOpen?:Open;children:React.ReactNode}){
 const [tab,setTab]=useState('chat');const uid=useId(),tabChat=useRef<HTMLButtonElement>(null),tabResults=useRef<HTMLButtonElement>(null);
 const bound=Boolean(project?.id);
 const scope={projectId:project?.id||'',visible,chat:!bound||tab==='chat',open:onOpen};
 const choose=(next:string)=>{setTab(next);(next==='chat'?tabChat:tabResults).current?.focus();};
 return <Studio.Provider value={bound?scope:null}><div className="gs-ai-studio"><div className="gs-ai-context" hidden={!bound}><span aria-hidden="true"><Icon kind="vector"/></span><div><small>当前工程</small><strong>{project?.name||'未命名工程'}</strong></div>{Number.isFinite(project?.layers?.length)&&<em>{project.layers.length} 个图层</em>}</div>
    {activeLayer&&<p className="gs-ai-active">当前图层：{activeLayer}{!!selectionCount&&' · 已选 '+selectionCount+' 个要素'}</p>}
    <div role="tablist" hidden={!bound} aria-label="GIS 助手视图" className="gs-ai-tabs" onKeyDown={e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();choose(e.key==='Home'?'chat':e.key==='End'?'results':tab==='chat'?'results':'chat');}}}>
      {[['chat','对话'],['results','项目成果']].map(([k,title])=><button type="button" key={k} role="tab" ref={k==='chat'?tabChat:tabResults} id={uid+k} aria-controls={uid+'panel'+k} aria-selected={tab===k} tabIndex={tab===k?0:-1} onClick={()=>setTab(k)}><Icon kind={k==='chat'?'chat':'report'}/>{title}</button>)}</div>
    <div role="tabpanel" aria-labelledby={uid+'chat'} id={uid+'panelchat'} className="gs-ai-panel gs-ai-panel-chat" hidden={bound&&tab!=='chat'}>{children}</div>
    <div role="tabpanel" aria-labelledby={uid+'results'} id={uid+'panelresults'} className="gs-ai-panel gs-ai-panel-results" hidden={tab!=='results'}>{bound&&<Shelf key={scope.projectId} scope={scope} active={tab==='results'}/>}</div>
 </div></Studio.Provider>;
}
