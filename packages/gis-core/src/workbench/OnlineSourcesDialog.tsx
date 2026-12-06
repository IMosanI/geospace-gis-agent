import {useDockedPanel} from './WorkspaceViews';
import React,{useEffect,useRef,useState} from 'react';
import {api} from './api';
import {useFloatingWindow} from './useFloatingWindow';

type Source={id:string;name:string;kind:string;endpoint:string;collections:{id:string;title:string}[];collections_truncated:boolean};
const labels:Record<string,string>={ogc_features:'OGC API Features',arcgis_features:'ArcGIS FeatureServer',geojson:'在线 GeoJSON'};
export function OnlineSourcesDialog({projectId,onClose,onImported}:{projectId:string;onClose:()=>void;onImported:(receipt:any)=>Promise<void>}){
 const docked=useDockedPanel();
 const Surface=docked?'section':'dialog';
 const dialog=useRef<HTMLDialogElement>(null),header=useFloatingWindow(dialog),lifetime=useRef<AbortController|null>(null),alive=useRef(false);
 const [sources,setSources]=useState<Source[]>([]),[adapters,setAdapters]=useState<any[]>([]),[sourceId,setSourceId]=useState(''),[collectionId,setCollectionId]=useState('');
 const [name,setName]=useState('在线数据'),[kind,setKind]=useState('ogc_features'),[endpoint,setEndpoint]=useState('');
 const [outputName,setOutputName]=useState('在线要素快照'),[bbox,setBbox]=useState(''),[limit,setLimit]=useState('1000');
 const [busy,setBusy]=useState('loading'),[error,setError]=useState(''),[success,setSuccess]=useState('');
 const retry=useRef<{fingerprint:string;key:string}|null>(null);
 const source=sources.find(item=>item.id===sourceId);
 function selectSource(item:Source|undefined){setSourceId(item?.id||'');setCollectionId(item?.collections[0]?.id||'');setOutputName(item?item.name+' · 快照':'在线要素快照');setSuccess('');}
 useEffect(()=>{
  alive.current=true;const abort=new AbortController();lifetime.current=abort;if(!docked)dialog.current?.showModal();
  Promise.all([api('GET','/v1/source-adapters',undefined,abort.signal,15000),api('GET','/v1/projects/'+projectId+'/sources',undefined,abort.signal,15000)]).then(([catalog,connections])=>{
   if(!alive.current||abort.signal.aborted)return;
   setAdapters(catalog.adapters);setKind(catalog.adapters[0]?.kind||'ogc_features');setSources(connections.sources);selectSource(connections.sources[0]);
  }).catch(e=>{if(alive.current&&!abort.signal.aborted)setError(e.message);}).finally(()=>{if(alive.current&&!abort.signal.aborted)setBusy('');});
  return()=>{alive.current=false;abort.abort();if(!docked)dialog.current?.close();};
 },[projectId]);
 async function connect(event:React.FormEvent){
  event.preventDefault();if(busy)return;setBusy('connect');setError('');setSuccess('');
  try{
   const url=new URL(endpoint.trim());if(url.protocol!=='https:'||url.username||url.password||url.search||url.hash)throw new Error('请输入不含查询参数、密码或片段的 HTTPS 服务地址');
   const value=await api('POST','/v1/projects/'+projectId+'/sources',{name:name.trim(),kind,endpoint:url.href},lifetime.current!.signal,75000);
   if(!alive.current)return;setSources(old=>[value,...old]);selectSource(value);setSuccess('连接已保存，请选择集合并导入要素快照。');
  }catch(e:any){if(alive.current)setError(e.message||'连接失败');}finally{if(alive.current)setBusy('');}
 }
 async function importSnapshot(event:React.FormEvent){
  event.preventDefault();if(busy||!source)return;setError('');setSuccess('');
  try{
   const max_features=Number(limit);if(!Number.isInteger(max_features)||max_features<1||max_features>10000)throw new Error('要素上限应为 1–10000 的整数');
   let bounds:number[]|undefined;
   if(bbox.trim()){
    bounds=bbox.split(/[,，]/).map(value=>Number(value.trim()));
    if(bounds.length!==4||bbox.split(/[,，]/).some(value=>!value.trim())||!bounds.every(Number.isFinite)||bounds[0]<-180||bounds[2]>180||bounds[1]<-90||bounds[3]>90||bounds[0]>=bounds[2]||bounds[1]>=bounds[3])throw new Error('范围格式：西,南,东,北；使用 WGS84 经度纬度，且西<东、南<北');
   }
   const body={collection_id:collectionId,name:outputName.trim(),max_features,...(bounds?{bbox:bounds}:{})};
   if(!body.name||!collectionId)throw new Error('请选择集合并填写图层名称');
   const fingerprint=JSON.stringify([source.id,body]);
   if(retry.current?.fingerprint!==fingerprint)retry.current={fingerprint,key:crypto.randomUUID()};
   setBusy('import');
   const receipt=await api('POST','/v1/projects/'+projectId+'/sources/'+source.id+'/import',{...body,request_key:retry.current.key},lifetime.current!.signal,75000);
   if(!alive.current)return;
   await onImported(receipt);if(!alive.current)return;
   setSuccess('已添加图层：'+receipt.descriptor.name+' · '+receipt.descriptor.feature_count+' 个要素。可在 GIS 助手中引用。');
  }catch(e:any){if(alive.current)setError(e.message||'导入失败');}finally{if(alive.current)setBusy('');}
 }
 return <Surface ref={dialog} role={docked?'region':undefined} data-workspace-panel={docked||undefined} className="gs-online-dialog" aria-labelledby="gs-online-title" onCancel={event=>{event.preventDefault();onClose();}}>
  <div {...header} className={'gs-panel-header '+(header.className||'')}><h2 id="gs-online-title">在线要素服务</h2>{!docked&&<button type="button" className="gs-panel-close" aria-label="关闭在线要素服务" onClick={onClose}>×</button>}</div>
  <div className="gs-online-body"><form className="gs-online-card" onSubmit={connect}><h3>添加连接</h3><label>连接名称<input aria-label="连接名称" value={name} onChange={e=>setName(e.target.value)} required maxLength={200} disabled={!!busy}/></label><label>服务类型<select aria-label="服务类型" value={kind} onChange={e=>setKind(e.target.value)} disabled={!!busy}>{adapters.map(item=><option key={item.kind} value={item.kind}>{labels[item.kind]||item.name}</option>)}</select></label><label>服务地址<input aria-label="在线服务地址" type="url" placeholder="https://…" value={endpoint} onChange={e=>setEndpoint(e.target.value)} required maxLength={2048} disabled={!!busy}/></label><p className="gs-muted">OGC 填写 API 根地址；ArcGIS 填写 FeatureServer 根地址；GeoJSON 填写文件地址。服务端仅访问允许的公共 HTTPS 主机。</p><button className="gs-primary" disabled={!!busy||!endpoint.trim()||!adapters.length}>{busy==='connect'?'正在读取服务…':'连接并读取集合'}</button></form>
  <form className="gs-online-card" onSubmit={importSnapshot}><h3>导入工程图层</h3><label>已保存连接<select aria-label="已保存连接" value={sourceId} onChange={e=>selectSource(sources.find(item=>item.id===e.target.value))} disabled={!!busy}><option value="">选择连接</option>{sources.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>{source&&<p className="gs-online-endpoint">{source.endpoint}</p>}<label>要素集合<select aria-label="要素集合" value={collectionId} onChange={e=>setCollectionId(e.target.value)} disabled={!!busy||!source}>{source?.collections.map(item=><option key={item.id} value={item.id}>{item.title||item.id}</option>)}</select></label>{source?.collections_truncated&&<p className="gs-muted">服务集合目录过大，仅展示前 100 项。</p>}<label>图层名称<input aria-label="在线图层名称" value={outputName} onChange={e=>setOutputName(e.target.value)} required maxLength={200} disabled={!!busy}/></label><label>查询范围（可选，WGS84）<input aria-label="在线查询范围" value={bbox} onChange={e=>setBbox(e.target.value)} placeholder="西,南,东,北" disabled={!!busy}/></label><label>完整查询的要素上限<input aria-label="在线要素上限" type="number" min="1" max="10000" step="1" value={limit} onChange={e=>setLimit(e.target.value)} disabled={!!busy}/></label><p className="gs-muted">导入保存独立快照和来源记录，供空间分析复用。超过上限会拒绝导入，请缩小范围；不保存不完整结果。</p><button className="gs-primary" disabled={!!busy||!source||!collectionId}>{busy==='import'?'正在导入完整快照…':'导入到当前工程'}</button></form></div>
  {busy==='loading'&&<p role="status">正在读取在线服务目录…</p>}{error&&<p className="gs-error" role="alert">{error}</p>}{success&&<p role="status">{success}</p>}
 </Surface>;
}
