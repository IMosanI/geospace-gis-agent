import React,{useEffect,useMemo,useRef,useState} from 'react';
import workerSource from 'geospace-browser-worker';
import {executeInWorker} from '../processing/executor.mjs';
import {selectionGeometryCollection,spatialRelationships} from '../processing/spatial-relations.mjs';
import {applySelectionMethod,selectionMethods} from './attributeQuery.mjs';
import {useFloatingWindow} from './useFloatingWindow.tsx';
import panelCss from './attribute-selection.css';

type Props={project:any;contents:any;activeLayerId:string|null;selection:any[];editing:boolean;onApply:(layerId:string,indices:number[])=>void;onClose:()=>void;onTable:(layerId:string)=>void};
function matchedIndices(result:any,invert:boolean):number[]{
  if(!invert)return result.indices;
  const found=new Set(result.indices);return result.eligible_indices.filter((index:number)=>!found.has(index));
}
export function LocationSelectionPanel({project,contents,activeLayerId,selection,editing,onApply,onClose,onTable}:Props){
  const element=useRef<HTMLElement>(null),header=useFloatingWindow(element);
  const layers=project.layers.filter((layer:any)=>layer.visible&&contents[layer.id]?.kind==='vector'&&contents[layer.id]?.geojson?.type==='FeatureCollection');
  const [targetId,setTargetId]=useState(activeLayerId||''),[sourceId,setSourceId]=useState(''),[scope,setScope]=useState('all'),[relationship,setRelationship]=useState('intersects'),[distance,setDistance]=useState('100'),[unit,setUnit]=useState('m'),[excludeSelf,setExcludeSelf]=useState(false),[invert,setInvert]=useState(false),[method,setMethod]=useState('new');
  const [completed,setCompleted]=useState<any>(null),[error,setError]=useState(''),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
  const operation=useRef<AbortController|null>(null);
  const target=layers.find((layer:any)=>layer.id===targetId)||layers[0],source=layers.find((layer:any)=>layer.id===sourceId)||layers.find((layer:any)=>layer.id!==target?.id)||target;
  const targetData=contents[target?.id]?.geojson,sourceData=contents[source?.id]?.geojson;
  const sourceSelected=selection.filter(hit=>hit.layerId===source?.id&&(!hit.version||hit.version===source?.resource.version)).map(hit=>hit.index);
  const selectedKey=scope==='selected'?JSON.stringify([...new Set(sourceSelected)].sort((a,b)=>a-b)):'all';
  const usesSpatial=!['switch','clear'].includes(method),distanceMode=relationship==='within_distance';
  const request=useMemo(()=>({project_id:project.id,target_id:target?.id,target_version:target?.resource.version,source_id:source?.id,source_version:source?.resource.version,target:targetData,selecting:sourceData,relationship,distance:Number(distance),unit,selectingIndices:selectedKey==='all'?null:JSON.parse(selectedKey),sameLayer:target?.id===source?.id,excludeSelf:excludeSelf&&target?.id===source?.id}),[project.id,target?.id,target?.resource.version,source?.id,source?.resource.version,targetData,sourceData,relationship,distance,unit,selectedKey,excludeSelf]);
  const latest=useRef<any>(null);latest.current={request,method,invert,selection,editing};
  useEffect(()=>{setCompleted(null);setError('');setMessage('');setBusy(false);return()=>{operation.current?.abort();operation.current=null;};},[request]);
  useEffect(()=>{operation.current?.abort();operation.current=null;setBusy(false);setMessage('');},[method,invert,editing]);
  const current=selection.filter(hit=>hit.layerId===target?.id).map(hit=>hit.index),result=completed?.request===request?completed.result:null;
  const matches=result?matchedIndices(result,invert):[];
  const next=applySelectionMethod(current,matches,targetData?.features.length||0,method);
  const validation=!target?'请先添加或显示矢量图层。':usesSpatial&&!source?'请选择来源图层。':usesSpatial&&scope==='selected'&&!sourceSelected.length?'来源图层没有选中要素，请先选择或改用全部要素。':usesSpatial&&distanceMode&&(!distance.trim()||!Number.isFinite(Number(distance))||Number(distance)<0||Number(distance)*(unit==='km'?1000:1)>1000000)?'距离须为 0～1000000 米或 0～1000 千米。':'';
  function commit(value:any,action:string,snapshot:any){
    const live=latest.current;
    if(live.request!==snapshot.request||live.method!==snapshot.method||live.invert!==snapshot.invert||live.editing)return;
    const found=value?matchedIndices(value,snapshot.invert):[];
    const previous=live.selection.filter((hit:any)=>hit.layerId===target.id).map((hit:any)=>hit.index);
    const indices=applySelectionMethod(previous,found,targetData.features.length,snapshot.method);
    onApply(target.id,indices);setMessage('已应用：当前图层选中 '+indices.length+' 个要素');if(action==='confirm')onClose();
  }
  async function run(action='preview'){
    if(validation||editing||operation.current)return;
    const snapshot={request,method,invert};
    if(!usesSpatial){if(action!=='preview')commit(null,action,snapshot);return;}
    if(result){if(action!=='preview')commit(result,action,snapshot);return;}
    const abort=new AbortController();operation.current=abort;setBusy(true);setError('');setMessage('');
    try{
      const value=await executeInWorker(workerSource,{...request,kind:'spatial-selection',target:selectionGeometryCollection(targetData),selecting:selectionGeometryCollection(sourceData)},{signal:abort.signal});
      if(operation.current!==abort||latest.current.request!==request||latest.current.editing)return;
      setCompleted({request,result:value});if(action!=='preview')commit(value,action,snapshot);
    }catch(reason:any){if(operation.current===abort&&!abort.signal.aborted)setError(reason.message);}
    finally{if(operation.current===abort){operation.current=null;setBusy(false);}}
  }
  function cancel(){operation.current?.abort();operation.current=null;setBusy(false);setMessage('计算已取消，选择集未改变。');}
  return <section ref={element} className="gs-tool gs-attribute-selection gs-location-selection" role="dialog" aria-label="按位置选取" style={{right:16,top:100,width:460,height:580}} onKeyDown={event=>{if(event.key==='Escape'){event.stopPropagation();onClose();}}}>
    <style>{panelCss}</style>
    <header {...header}><span>按位置选取</span><button aria-label="关闭按位置选取" onClick={onClose}>×</button></header>
    <div className="gs-tool-fields">
      <label>输入图层（要选取的要素）<select aria-label="位置选取输入图层" value={target?.id||''} onChange={event=>setTargetId(event.target.value)}>{!layers.length&&<option value="">没有可用的矢量图层</option>}{layers.map((layer:any)=><option key={layer.id} value={layer.id}>{layer.name}</option>)}</select></label>
      <label>选择方式<select aria-label="位置选取方式" value={method} onChange={event=>setMethod(event.target.value)}>{selectionMethods.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
      <fieldset disabled={!usesSpatial}>
        <legend>空间关系</legend>
        <label>关系<select aria-label="空间关系" value={relationship} onChange={event=>setRelationship(event.target.value)}>{spatialRelationships.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
        <p className="gs-muted">{spatialRelationships.find(([value])=>value===relationship)?.[2]}</p>
        <label>选择图层（用于判断的要素）<select aria-label="位置选取选择图层" value={source?.id||''} onChange={event=>setSourceId(event.target.value)}>{!layers.length&&<option value="">没有可用的矢量图层</option>}{layers.map((layer:any)=><option key={layer.id} value={layer.id}>{layer.name}</option>)}</select></label>
        <label>来源范围<select aria-label="位置选取来源范围" value={scope} onChange={event=>setScope(event.target.value)}><option value="all">全部要素（{sourceData?.features.length||0}）</option><option value="selected">仅已选要素（{sourceSelected.length}）</option></select></label>
        <label className="gs-query-check"><input type="checkbox" disabled={target?.id!==source?.id} checked={excludeSelf} onChange={event=>setExcludeSelf(event.target.checked)}/>同图层时排除要素自身</label>
        {distanceMode&&<><div className="gs-location-distance"><label>搜索距离<input aria-label="搜索距离" type="number" min="0" step="any" value={distance} onChange={event=>setDistance(event.target.value)}/></label><label>单位<select aria-label="搜索距离单位" value={unit} onChange={event=>setUnit(event.target.value)}><option value="m">米</option><option value="km">千米</option></select></label></div><p className="gs-muted">区域内统一投影到 UTM 后计算最短平面距离，包含阈值边界。支持相邻分带数据，范围跨度各不超过 5°。</p></>}
        <label className="gs-query-check"><input type="checkbox" checked={invert} onChange={event=>setInvert(event.target.checked)}/>反转空间关系结果</label>
      </fieldset>
      {!usesSpatial&&<p>此方式忽略空间关系和选择图层，仅操作输入图层的选择集。</p>}
      <p className="gs-muted">二维关系；无几何要素不参与空间判断。不会修改源数据。</p>
      {(validation||error)&&<p role="alert" className="gs-query-error">{validation||error}</p>}
      {editing&&<p role="alert">编辑期间锁定选择，保存或取消编辑后可应用。</p>}
      {message&&<p role="status">{message}</p>}
    </div>
    <div className="gs-query-result" role="status">当前图层 {targetData?.features.length||0} 个要素 · 已选 {current.length}<br/>{busy?'正在计算空间关系…':result||!usesSpatial?`匹配 ${matches.length} 个要素 · 应用后选中 ${next.length} 个要素`:'点击“预览”或“应用”计算空间关系'}{result&&<><br/>{distanceMode?`距离计算：${result.calculation_crs||'无有效几何'} · ${result.distance_m} 米`:'已完成二维空间判断'} · 忽略无几何要素 {result.skipped_target+result.skipped_selecting} 个</>}</div>
    <footer>{busy?<button onClick={cancel}>取消计算</button>:<button disabled={!!validation||editing||!usesSpatial} onClick={()=>void run()}>预览</button>}<button disabled={!target} onClick={()=>onTable(target.id)}>属性表</button><button disabled={!!validation||editing||busy} onClick={()=>void run('apply')}>应用</button><button className="gs-primary" disabled={!!validation||editing||busy} onClick={()=>void run('confirm')}>确定</button></footer>
  </section>;
}
