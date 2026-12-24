import React,{useEffect,useRef,useState} from 'react';
import {useFloatingWindow} from './useFloatingWindow.tsx';
import {retainedSelection,recordAttributeTransition} from './attributeEditing.mjs';
import {captureSelection} from './selectionActions.mjs';
import {api} from './api.ts';
import {mergeSelection,featureKey,selectionReferences} from './featureSelection.mjs';

export function useFeatureWorkspace({project,contents,activeLayerId,onActive,onRefresh,onAgent,onStartEdit}:any){
 const [selection,setSelection]=useState<any[]>([]),[mode,setMode]=useState<'click'|'box'>('click'),[context,setContext]=useState<any>(null),[panel,setPanel]=useState(false),[edit,setEdit]=useState<any>(null),[changes,setChanges]=useState<Record<string,any>>({}),[history,setHistory]=useState<any[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const epoch=useRef(0),retry=useRef<any>(null),currentProject=useRef(project?.id);currentProject.current=project?.id;
 const attributeTransitions=useRef(new Map()),attributePending=useRef(new Map()),latestWorkspace=useRef({project,contents});latestWorkspace.current={project,contents};
 function reconcileAttributes(){const latest=latestWorkspace.current;setSelection(old=>retainedSelection(old,latest.project,latest.contents,attributeTransitions.current,attributePending.current));}
 function beginAttributes(projectId:string,layerId:string,resource:any){const token=crypto.randomUUID();attributePending.current.set(token,{projectId,layerId,resource});return token;}
 function finishAttributes(token:string){if(attributePending.current.delete(token))reconcileAttributes();}
 async function acceptAttributes(receipt:any){if(currentProject.current!==receipt.project_id)return;recordAttributeTransition(attributeTransitions.current,receipt);reconcileAttributes();await onRefresh(receipt.project_id);}
 const [selectionAction,setSelectionAction]=useState<any>(null);
 const [calculationAction,setCalculationAction]=useState<any>(null);
 function openCalculation(layerId=activeLayerId){if(edit)return;const layer=project?.layers.find((l:any)=>l.id===layerId);if(!layer||contents[layerId]?.kind!=="vector")return;setCalculationAction({id:crypto.randomUUID(),layerId,resource:{...layer.resource},indices:selection.filter(h=>h.layerId===layerId&&h.version===layer.resource.version).map(h=>h.index)});setContext(null);}
 function openSelectionAction(mode:string, sourceId?:string, toolId?:string){
   if(edit)return;
   const groups=captureSelection(project,contents,selection,activeLayerId).filter(group=>!sourceId||group.layerId===sourceId);
   if(groups.length){setSelectionAction({id:crypto.randomUUID(),mode,groups,toolId});setContext(null);}}
 const [queryOpen,setQueryOpen]=useState(false),[locationOpen,setLocationOpen]=useState(false);
 useEffect(()=>{setQueryOpen(false);setLocationOpen(false);setSelectionAction(null);setCalculationAction(null);},[project?.id]);
 function openQuery(){if(edit)return;setQueryOpen(true);setLocationOpen(false);setContext(null);}
 function openLocation(){if(edit)return;setLocationOpen(true);setQueryOpen(false);setContext(null);}
 useEffect(()=>{epoch.current++;attributeTransitions.current.clear();attributePending.current.clear();setSelection([]);setContext(null);setPanel(false);setEdit(null);setChanges({});setHistory([]);setError('');setBusy(false);},[project?.id]);
 useEffect(()=>{setSelection(old=>retainedSelection(old,project,contents,attributeTransitions.current,attributePending.current));},[project?.layers,contents]);
 useEffect(()=>{if(edit&&project?.layers.find((l:any)=>l.id===edit.layerId)?.resource.version!==edit.resource.version){setEdit(null);setChanges({});setHistory([]);setError('图层数据已变化，编辑草稿已停止。请重新选择要素。');}},[project?.layers,edit]);
 function select(hits:any[],additive=false){if(edit)return;setSelection(old=>mergeSelection(old,hits.map(h=>({...h,version:project?.layers.find((l:any)=>l.id===h.layerId)?.resource.version})),additive));if(hits[0])onActive(hits[0].layerId);setContext(null);}
 function selectLayer(layerId:string,indices:number[]){
  if(edit)return;
  const layer=project?.layers.find((l:any)=>l.id===layerId),items=contents[layerId]?.geojson?.features;
  if(!layer?.visible||!items)return;
  const hits=[...new Set(indices)].filter(index=>Number.isInteger(index)&&index>=0&&items[index]).map(index=>({layerId,index,version:layer.resource.version}));
  setSelection(old=>[...old.filter(h=>h.layerId!==layerId),...hits]);onActive(layerId);setContext(null);
 }
 function openContext(value:any){if(edit)return;const hit=value.hits[0];if(hit&&!selection.some(h=>featureKey(h)===featureKey(hit)))select([hit]);setContext(value);}
 function beginEdit(){const hit=selection[0],layer=project?.layers.find((l:any)=>l.id===hit?.layerId);if(!layer)return;const chosen=selection.filter(h=>h.layerId===layer.id);if(chosen.length>1000){setError('单次最多编辑 1000 个要素，请减少选择。');setPanel(true);setContext(null);return;}onStartEdit?.();setSelection(chosen);setEdit({layerId:layer.id,resource:{...layer.resource}});setChanges({});setHistory([]);setPanel(true);setContext(null);setError('');retry.current=null;}
 function patch(next:Record<string,any>){setHistory(old=>[...old.slice(-19),changes]);setChanges(next);setError('');}
 function geometry(values:any[]){const next={...changes};for(const v of values){if(v.layerId!==edit?.layerId)continue;const key=featureKey(v),original=next[key]||contents[v.layerId]?.geojson?.features[v.index];if(original)next[key]={...original,geometry:v.geometry};}patch(next);}
 function cancel(){setEdit(null);setChanges({});setHistory([]);setError('');setContext(null);}
 function send(){
  const references=project?selectionReferences(project,selection):[];
  if(references.length){onAgent({id:crypto.randomUUID(),references});setContext(null);}
 }
 async function save(){if(!edit||!Object.keys(changes).length||busy)return;const token=epoch.current,id=project.id,body={expected_resource:edit.resource,changes:Object.entries(changes).map(([key,feature])=>({index:Number(key.slice(key.lastIndexOf(':')+1)),feature}))},fingerprint=JSON.stringify(body);
  if(retry.current?.fingerprint!==fingerprint)retry.current={fingerprint,key:crypto.randomUUID()};setBusy(true);setError('');
  try{await api('POST','/v1/projects/'+id+'/layers/'+edit.layerId+'/features',{...body,request_key:retry.current.key});if(token!==epoch.current||currentProject.current!==id)return;cancel();await onRefresh(id);}
  catch(e:any){if(token===epoch.current)setError(e.message);}finally{if(token===epoch.current)setBusy(false);}
 }
 return {beginAttributes,finishAttributes,acceptAttributes,calculationAction,setCalculationAction,openCalculation,selection,mode,setMode,context,setContext,panel,setPanel,queryOpen,setQueryOpen,openQuery,selectionAction,setSelectionAction,openSelectionAction,locationOpen,setLocationOpen,openLocation,edit,changes,history,error,setError,busy,select,selectLayer,openContext,beginEdit,geometry,cancel,send,save,patch,
  undo:()=>{if(history.length){setChanges(history.at(-1));setHistory(old=>old.slice(0,-1));}},
 };
}

function FeatureInspector({editing,busy,onClose,children}:any){
 const element=useRef<HTMLElement>(null),header=useFloatingWindow(element);
 return <section ref={element} className="gs-feature-panel" role="dialog" aria-label="要素属性与查询" onKeyDown={event=>{
  if(event.key==='Escape'&&!busy){event.stopPropagation();onClose();}
 }}><header {...header}><strong>{editing?'编辑选中要素':'要素属性与查询'}</strong><button aria-label="收起要素检视" disabled={busy} onClick={onClose}>×</button></header>{children}</section>;
}

export function FeatureWorkspace({state:s,project,contents,activeLayerId,onTable,canEdit=true,canSnapshot=true,canCalculate=true}:any){
 const [properties,setProperties]=useState(''),[propertiesError,setPropertiesError]=useState('');
 const hit=s.selection[0],feature=hit?contents[hit.layerId]?.geojson?.features?.[hit.index]:null,key=hit?featureKey(hit):'',draft=Object.hasOwn(s.changes,key)?s.changes[key]:feature;
 useEffect(()=>{setProperties(JSON.stringify(draft?.properties??{},null,2));setPropertiesError('');},[draft]);
 useEffect(()=>{if(!s.context)return;const close=(e:KeyboardEvent)=>{if(e.key==='Escape')s.setContext(null);};document.addEventListener('keydown',close);return()=>document.removeEventListener('keydown',close);},[s.context]);
 if(!project)return null;
 const planar=project.view.mode==='2d';
 function property(field:string,value:any){s.patch({...s.changes,[key]:{...draft,properties:{...draft.properties,[field]:value}}});}
 return <>
 {s.context&&<><div className="gs-context-dismiss" onClick={()=>s.setContext(null)}/><div className="gs-feature-context" role="menu" aria-label="地图快捷菜单" style={{left:Math.min(s.context.x,window.innerWidth-230),top:Math.min(s.context.y,window.innerHeight-390)}}>
 <button role="menuitem" disabled={!s.selection.length} onClick={()=>{s.setPanel(true);s.setContext(null);}}>查看要素属性</button><button role="menuitem" onClick={()=>{onTable();s.setContext(null);}}>打开属性表</button><button role="menuitem" disabled={!canCalculate} onClick={()=>s.openCalculation(activeLayerId)}>字段计算器</button><button role="menuitem" onClick={s.openQuery}>按属性选取</button><button role="menuitem" onClick={s.openLocation}>按位置选取</button><button role="menuitem" disabled={!s.selection.length} onClick={s.send}>发送选中要素到 Agent</button><button role="menuitem" disabled={!s.selection.length||!planar||!canEdit} onClick={s.beginEdit}>编辑属性与几何</button><button role="menuitem" disabled={!s.selection.length||!canSnapshot} onClick={()=>s.openSelectionAction('export')}>导出选中要素为新图层</button><button role="menuitem" disabled={!s.selection.length||!canSnapshot} onClick={()=>s.openSelectionAction('analyze')}>仅对选中要素运行分析</button><button role="menuitem" onClick={()=>s.select([])}>清除选择</button></div></>}
 {s.panel&&<FeatureInspector editing={!!s.edit} busy={s.busy} onClose={()=>s.setPanel(false)}>
 {!s.edit&&<><button onClick={s.openQuery}>打开按属性选取面板</button><p>已选择 {s.selection.length} 个要素 · 地图与属性表同步</p></>}
 {feature&&<><strong>{project.layers.find((l:any)=>l.id===hit.layerId)?.name} · 原始序号 {hit.index+1}</strong>{s.selection.length>1&&<select aria-label="当前选中要素" value={key} disabled={!!s.edit} onChange={e=>{const found=s.selection.find((h:any)=>featureKey(h)===e.target.value);s.select([found,...s.selection.filter((h:any)=>h!==found)]);}}>{s.selection.map((h:any)=><option key={featureKey(h)} value={featureKey(h)}>{project.layers.find((l:any)=>l.id===h.layerId)?.name} · {h.index+1}</option>)}</select>}
 {s.edit?<>{draft&&Object.entries(draft.properties||{}).map(([field,value])=><label key={field}>{field}<select aria-label={field+' 字段类型'} disabled={s.busy} value={value===null?'null':typeof value} onChange={e=>property(field,e.target.value==='number'?0:e.target.value==='boolean'?false:e.target.value==='null'?null:'')}><option value="string">文本</option><option value="number">数值</option><option value="boolean">布尔值</option><option value="null">空值</option>{typeof value==='object'&&value!==null&&<option value="object">JSON 对象 / 数组</option>}</select>{typeof value==='boolean'?<select aria-label={'编辑 '+field} disabled={s.busy} value={String(value)} onChange={e=>property(field,e.target.value==='true')}><option value="true">是</option><option value="false">否</option></select>:value!==null&&typeof value!=='object'?<input aria-label={'编辑 '+field} disabled={s.busy} type={typeof value==='number'?'number':'text'} step="any" value={String(value)} onChange={e=>property(field,typeof value==='number'?(e.target.value===''?null:Number(e.target.value)):e.target.value)}/>:null}</label>)}<details><summary>高级属性 JSON / 添加字段</summary><label>属性（JSON，保留字段类型）<textarea rows={9} spellCheck={false} value={properties} onChange={e=>setProperties(e.target.value)}/></label><button disabled={s.busy||!draft} onClick={()=>{try{const parsed=JSON.parse(properties);if(parsed===null||Array.isArray(parsed)||typeof parsed!=='object')throw new Error('属性必须为 JSON 对象');s.patch({...s.changes,[key]:{...draft,properties:parsed}});setPropertiesError('');}catch(e:any){setPropertiesError(e.message);}}}>应用属性到草稿</button></details><button disabled={s.busy||!draft} onClick={()=>s.patch({...s.changes,[key]:null})}>标记删除当前要素</button>{draft===null&&<p>当前要素已标记删除，保存后生效。</p>}<p>支持拖动点和顶点，在线段上插入顶点，Alt+单击删除顶点。</p><button disabled={!s.history.length||s.busy} onClick={s.undo}>撤销修改</button><button disabled={s.busy} onClick={s.cancel}>取消编辑</button><button disabled={s.busy||!Object.keys(s.changes).length} onClick={s.save}>{s.busy?'保存中…':'保存编辑'}</button></>:<><dl>{Object.entries(feature.properties||{}).map(([k,v])=><React.Fragment key={k}><dt>{k}</dt><dd>{typeof v==='object'?JSON.stringify(v):String(v)}</dd></React.Fragment>)}</dl><button disabled={!planar||!canEdit} onClick={s.beginEdit}>编辑属性与几何</button><button onClick={s.send}>发送到 Agent 草稿</button></>}
 </>}{(s.error||propertiesError)&&<p role="alert" className="gs-error">{s.error||propertiesError}</p>}</FeatureInspector>}{!s.panel&&s.error&&<p className="gs-feature-notice gs-error" role="alert">{s.error}</p>}</>;
}

export function FeatureCommands({state:s,project,activeLayerId,onTable,canSnapshot=true,canCalculate=true,showMapModes=true}:any){
 const planar=project?.view.mode==="2d";
 return <div className="gs-feature-commands" role="toolbar" aria-label="地图要素操作">
 {s.edit?<>
 <button aria-expanded={s.panel} disabled={s.busy} onClick={()=>s.setPanel(!s.panel)}>编辑面板</button>
 <button disabled={s.busy||!Object.keys(s.changes).length} onClick={s.save}>{s.busy?'保存中…':'保存编辑'}</button>
 <button disabled={s.busy||!s.history.length} onClick={s.undo}>撤销修改</button>
 <button disabled={s.busy} onClick={s.cancel}>取消编辑</button>
 <small>拖动顶点修改几何；保存后生效</small>
 </>:<>
 {showMapModes&&<> <button aria-pressed={s.mode==='click'} disabled={!planar} onClick={()=>s.setMode('click')}>点选</button><button aria-pressed={s.mode==='box'} disabled={!planar} onClick={()=>s.setMode('box')}>框选</button></>}<button disabled={!project||!!s.edit} onClick={onTable}>打开属性表</button><button disabled={!canCalculate||!project?.layers.some((l:any)=>l.id===activeLayerId)} onClick={()=>s.openCalculation(activeLayerId)}>字段计算器</button><button aria-expanded={s.queryOpen} onClick={s.openQuery}>按属性选取</button><button aria-expanded={s.locationOpen} onClick={s.openLocation}>按位置选取</button><button aria-expanded={s.panel} onClick={()=>s.setPanel(!s.panel)}>属性 / 查询</button><button disabled={!s.selection.length} onClick={()=>s.select([])}>清除选择 ({s.selection.length})</button><button disabled={!s.selection.length} onClick={s.send}>发送到 Agent</button><button disabled={!s.selection.length||!canSnapshot} onClick={()=>s.openSelectionAction('export')}>导出选中要素</button><button disabled={!s.selection.length||!canSnapshot} onClick={()=>s.openSelectionAction('analyze')}>仅分析选中要素</button><small>{planar?'Shift 点选可增减选择':'三维支持点选，切换二维可框选或编辑几何'}</small>
 </>}</div>;
}
