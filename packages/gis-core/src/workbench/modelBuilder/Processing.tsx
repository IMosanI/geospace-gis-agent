import React,{useState,useEffect} from 'react';
import {api} from '../api';
import {algorithmNames} from '../QgisCatalog';
import {appendBinding,outputKind} from './processing.mjs';

const path='/v1/providers/qgis/algorithms';
function historyList(key:string):string[]{
  try{const value=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(value)?value:[];}catch{return [];}
}
export function useProcessing(graph:any,tools:any[],setTools:any){
  const [error,setError]=useState('');
  const qgis=tools.find(t=>t.id==='qgis.run');
  const ids=JSON.stringify([...new Set(graph.nodes.filter((n:any)=>n.tool_id==='qgis.run').map((n:any)=>n.parameters.algorithm_id))]);
  function remember(id:string,contract:any){
    setTools((old:any[])=>old.map(t=>t.id==='qgis.run'?{...t,contracts:{...t.contracts,[id]:contract}}:t));
  }
  useEffect(()=>{
    if(!qgis)return;
    const abort=new AbortController();
    setError('');
    for(const id of JSON.parse(ids)){
      if(qgis.contracts?.[id]||!/^native:[a-z][a-z0-9_]*$/.test(id))continue;
      api('GET',path+'/'+id,undefined,abort.signal).then(h=>{if(!abort.signal.aborted)remember(id,h.geospace_execution);})
        .catch(e=>{if(!abort.signal.aborted)setError(e.message);});
    }
    return ()=>abort.abort();
  },[ids,!!qgis]);
  return {qgis,remember,error};
}
export function ProcessingLibrary({qgis,remember,add,template}:any){
  const [catalog,setCatalog]=useState<any>(),[search,setSearch]=useState(''),[filter,setFilter]=useState('');
  const [current,setCurrent]=useState<any>(),[error,setError]=useState(''),[revision,refresh]=useState(0);
  const [stars,setStars]=useState(()=>historyList('gs.qgis.stars')),[recent,setRecent]=useState(()=>historyList('gs.qgis.recent'));
  const [open,setOpen]=useState(false);
  useEffect(()=>{
    if(!open)return;
    const c=new AbortController();setError('');
    api('GET',path+(revision?'?refresh=true':''),undefined,c.signal).then(setCatalog).catch(e=>{if(!c.signal.aborted)setError(e.message);});
    return ()=>c.abort();
  },[open,revision]);
  useEffect(()=>{
    if(!current)return;
    const c=new AbortController(),id=current.id;setError('');
    api('GET',path+'/'+id,undefined,c.signal).then(h=>{if(!c.signal.aborted)remember(id,h.geospace_execution);}).catch(e=>{if(!c.signal.aborted)setError(e.message);});
    return ()=>c.abort();
  },[current,revision]);
  const all:any[]=catalog?.algorithms||[];
  const choices=all.filter(a=>(!filter||(filter==='stars'?stars.includes(a.id):filter==='recent'?recent.includes(a.id):a.provider===filter||a.group===filter))&&
    search.trim().toLowerCase().split(/\s+/).every(w=>[a.id,a.name,a.group,algorithmNames[a.id]].join(' ').toLowerCase().includes(w)));
  const contract=qgis.contracts?.[current?.id];
  function track(){
    const list=[current.id,...recent.filter(x=>x!==current.id)].slice(0,12);
    setRecent(list);localStorage.setItem('gs.qgis.recent',JSON.stringify(list));
  }
  return <details className="gs-processing" onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary>QGIS Processing {catalog?.count}</summary>
    <button onClick={()=>template(false)}>赣州 RSEI · 四期统计</button>
    <button onClick={()=>template(true)}>单栅格分区统计模板</button>
    <input aria-label="搜索 Processing" placeholder="中文、名称或算法 ID" value={search} onChange={e=>setSearch(e.target.value)}/>
    <select aria-label="提供者或分组" value={filter} onChange={e=>setFilter(e.target.value)}>
      <option value="">所有提供者和分组</option><option value="stars">收藏</option><option value="recent">最近使用</option>
      {[...new Set<string>(all.flatMap(a=>[a.provider,a.group]).filter(Boolean))].sort().map(x=><option key={x}>{x}</option>)}
    </select>
    <small>{catalog?.version} · {choices.length} 项</small> <button onClick={()=>refresh(x=>x+1)}>刷新</button>
    {error&&<p role="alert">{error}</p>}
    {current&&<section>
      <strong>{algorithmNames[current.id]||current.name}</strong><small>{current.id}</small>
      <button onClick={()=>{const list=stars.includes(current.id)?stars.filter(x=>x!==current.id):[...stars,current.id];setStars(list);localStorage.setItem('gs.qgis.stars',JSON.stringify(list));}}>{stars.includes(current.id)?'★ 已收藏':'☆ 收藏'}</button>
      {!contract?!error&&'读取参数…':contract.supported?
        <button className="gs-primary" draggable onDragStart={e=>{track();e.dataTransfer.setData('application/x-geospace-tool',current.id);}} onClick={()=>{track();add('tool',{...qgis,processing:current.id});}}>＋ 加入画布</button>
        :<p>仅浏览 · {contract.reasons.join(' / ')}</p>}
      {contract&&<small>{Object.keys(contract.parameters).join(' · ')} → {Object.keys(contract.outputs).join(' / ')}</small>}
    </section>}
    <div>{choices.map(a=><button key={a.id} aria-pressed={a.id===current?.id} onClick={()=>setCurrent(a)}>{stars.includes(a.id)?'★ ':''}{algorithmNames[a.id]||a.name}<small>{a.id}</small></button>)}</div>
  </details>;
}

export function ProcessingEditor({node,graph,tool,onChange,onConnect,onDisconnect,onKeep,onBranch,contents,catalog,project}:any){
  const data=node.parameters,c=tool.contracts?.[data.algorithm_id];
  const update=(patch:any)=>onChange({...node,parameters:{...data,...patch}});
  if(!c?.supported)return <p>{data.algorithm_id} · {c?.reasons.join(' / ')||'等待本机参数定义'}</p>;
  return <>
    <strong>QGIS · {data.algorithm_id}</strong>
    {Object.values(c.parameters).map((p:any)=>{
      const v=data.parameters?.[p.name]??p.default;
      const change=(x:any)=>{const values={...data.parameters};if(x==null)delete values[p.name];else values[p.name]=x;update({parameters:values});};
      const label=p.label+(p.optional?'':' *');
      if(p.kind==='unsupported')return null;
      if(p.kind==='resource'){
        const refs=[data.bindings?.[p.name]||[]].flat();
        return <section key={p.name}><strong>{label}</strong>
          {refs.map((ref:string)=>{
            const [kind,i]=ref.split(':'),port=(kind==='vector'?'sources:':'rasters:')+i;
            const edge=graph.edges.find((e:any)=>e.target===node.id&&e.target_port===port);
            return <label key={port}>{p.name} · {kind}
              <select value={edge?.source||''} onChange={e=>e.target.value?onConnect(e.target.value,node.id,port):onDisconnect(node.id,port)}>
                <option value="">请选择上游节点…</option>
                {graph.nodes.filter((n:any)=>n.id!==node.id&&(n.kind==='input'?contents[n.layer_id]?.kind:outputKind(catalog.find((t:any)=>t.id===n.tool_id),n))===kind).map((n:any)=><option key={n.id} value={n.id}>{n.label}</option>)}
              </select></label>;
          })}
          {(!refs.length||p.resource_kind==='multiple')&&(p.allowed_resource_kinds||[p.resource_kind]).map((k:string)=><button key={k} disabled={data[k==='vector'?'sources':'rasters']?.length>=8} onClick={()=>{const next=structuredClone(data);next.sources??=[];next.rasters??=[];appendBinding(next,p,k);update(next);}}>＋ {k==='vector'?'矢量':'栅格'}端口</button>)}
        </section>;
      }
      const parent=data.bindings?.[p.parent];
      const port=typeof parent==='string'?parent.replace('vector:','sources:').replace('raster:','rasters:'):'';
      const [slot,index]=port.split(':');
      const fixed=data[slot]?.[Number(index)];
      const source=graph.edges.find((e:any)=>e.target===node.id&&e.target_port===port)?.source;
      const layerId=graph.nodes.find((n:any)=>n.id===source)?.layer_id||project.layers.find((l:any)=>l.resource.id===fixed?.id)?.id;
      const fields=contents[layerId]?.descriptor?.fields;
      if(p.kind==='field'&&fields?.length)return <label key={p.name}>{label}
        <select multiple={p.multiple} value={p.multiple?[v??[]].flat():v??''} onChange={e=>change(p.multiple?Array.from(e.target.selectedOptions,x=>x.value):e.target.value||null)}>
          {!p.multiple&&<option value="">选择字段…</option>}{fields.map((f:any)=><option key={f.name}>{f.name}</option>)}
        </select></label>;
      const numeric=['band','number','distance'].includes(p.kind);
      return <label key={p.name} title={p.help}>{label}
        {p.kind==='boolean'?<select value={String(v??'')} onChange={e=>change(e.target.value===''?null:e.target.value==='true')}><option value="">默认</option><option value="true">是</option><option value="false">否</option></select>:
        p.kind==='enum'?<select multiple={p.multiple} value={p.multiple?[v??[]].flat().map(String):String(v??'')} onChange={e=>{const items=Array.from(e.target.selectedOptions,x=>p.static_strings?x.value:Number(x.value));change(e.target.value===''?null:p.multiple?items:items[0]);}}>
          {!p.multiple&&<option value="">默认</option>}{p.options.map((o:string,i:number)=><option key={i} value={p.static_strings?o:i}>{o}</option>)}</select>:
        <input type={numeric?'number':'text'} step={p.integer||p.kind==='band'?1:'any'} placeholder={p.kind==='extent'?'西,南,东,北':p.name} value={Array.isArray(v)?v.join(','):v??''} onChange={e=>{const s=e.target.value;change(!s?null:numeric?Number(s):p.kind==='extent'?s.split(',').map(Number):p.multiple?s.split(','):s);}}/>}
      </label>;
    })}
    <label>计算坐标系<input placeholder="自动 · EPSG 编码" value={data.calculation_crs||''} onChange={e=>update({calculation_crs:e.target.value||null})}/></label>
    <label>发布端口<select value={data.output_parameter||'OUTPUT'} onChange={e=>update({output_parameter:e.target.value})}>{Object.entries(c.outputs).map(([k,v]:any)=><option key={k} value={k}>{k} · {v.kind}</option>)}</select></label>
    {Object.keys(c.outputs).filter(k=>k!==(data.output_parameter||'OUTPUT')).map(k=><button key={k} title="复制输入和参数，独立执行该端口" onClick={()=>onBranch(node,k)}>＋ 建立 {k} 分支</button>)}
    <button onClick={()=>onKeep(node.id)}>＋ 保留这个成果</button>
  </>;
}
