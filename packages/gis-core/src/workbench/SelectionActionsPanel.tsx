import React,{useEffect,useRef,useState} from 'react';
import {api,download,toolName} from './api.ts';
import {selectionInputField} from './selectionActions.mjs';
// @ts-expect-error Legacy extensionless dialog entry is validated by host builds and DOM regressions.
import {ToolDialog} from './ToolDialog';
import {useFloatingWindow} from './useFloatingWindow.tsx';
import panelCss from './attribute-selection.css';

export function SelectionActionsPanel({action,project,contents,tools,editing,onClose,onAccepted,onViewTask}:any){
 const element=useRef<HTMLElement>(null),header=useFloatingWindow(element),alive=useRef(true),retry=useRef<any>(null),saved=useRef<any>(null);
 const [layerId,setLayerId]=useState(action.groups[0]?.layerId||''),[name,setName]=useState((action.groups[0]?.name||'图层').slice(0,180)+'·选中要素'),[toolId,setToolId]=useState(action.toolId || 'vector.buffer'),[busy,setBusy]=useState(false),[error,setError]=useState(''),[receipt,setReceipt]=useState<any>(null);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 const group=action.groups.find((item:any)=>item.layerId===layerId),origin=project.layers.find((item:any)=>item.id===layerId);
 const stale=!origin||['kind','id','version'].some(key=>origin.resource[key]!==group?.resource[key]);
 const options=tools.filter((tool:any)=>selectionInputField(tool,group?.geometryTypes||[]));
 const tool=options.find((item:any)=>item.id===toolId)||options[0],analysis=action.mode==='analyze';
 const snapshotLayer=receipt&&project.layers.find((item:any)=>item.id===receipt.layer_id);
 const field=tool&&selectionInputField(tool,group?.geometryTypes||[]);
 async function submit(){
  if(!group||stale||editing||busy||!name.trim()||analysis&&!tool)return;
  const body={expected_resource:group.resource,indices:group.indices,name:name.trim(),visible:!analysis},fingerprint=JSON.stringify({layerId,...body});
  if(retry.current?.fingerprint!==fingerprint){retry.current={fingerprint,key:crypto.randomUUID()};saved.current=null;}
  setBusy(true);setError('');
  try{
   const result=saved.current||await api('POST','/v1/projects/'+project.id+'/layers/'+layerId+'/selection',{...body,request_key:retry.current.key});saved.current=result;
   if(!alive.current)return;setReceipt(result);await onAccepted(result,!analysis);
  }catch(reason:any){if(alive.current)setError(reason.message);}finally{if(alive.current)setBusy(false);}
 }
 if(analysis&&receipt&&tool&&snapshotLayer&&contents[receipt.layer_id])return <ToolDialog tool={tool} project={project} contents={contents} initialLayerId={receipt.layer_id} fixedSelection={{field,layerId:receipt.layer_id,resource:receipt.resource,count:receipt.selected_count}} offset={0} onViewTask={onViewTask} onClose={onClose} onAccepted={()=>void onAccepted(receipt,false)}/>;
 return <section ref={element} className="gs-tool gs-attribute-selection" role="dialog" aria-label={analysis?'仅分析选中要素':'导出选中要素'} style={{right:16,top:100,width:460,height:440}}><style>{panelCss}</style>
  <header {...header}><span>{analysis?'仅分析选中要素':'导出选中要素为新图层'}</span><button aria-label="关闭选择操作" onClick={onClose}>×</button></header>
  <div className="gs-tool-fields"><fieldset disabled={busy||!!receipt}>
   <label>来源图层<select aria-label="选中要素来源图层" value={layerId} onChange={event=>{setLayerId(event.target.value);setName(action.groups.find((item:any)=>item.layerId===event.target.value).name.slice(0,180)+'·选中要素');}}>{action.groups.map((item:any)=><option key={item.layerId} value={item.layerId}>{item.name}（{item.indices.length} 个已选）</option>)}</select></label>
   <p>已固定打开面板时的选择：{group?.indices.length||0} 个要素。后续地图选择变化不会扩大范围。</p>
   {action.groups.length>1&&<p className="gs-muted">多个图层分别处理，本次仅处理上方来源图层。</p>}
   <label>新图层名称<input aria-label="选择结果图层名称" value={name} maxLength={200} onChange={event=>setName(event.target.value)}/></label>
   {analysis&&<label>分析工具<select aria-label="选中要素分析工具" value={tool?.id||''} onChange={event=>setToolId(event.target.value)}>{!options.length&&<option value="">没有兼容的矢量工具</option>}{options.map((item:any)=><option key={item.id} value={item.id}>{toolName(item)}</option>)}</select></label>}
  </fieldset>
  {analysis&&<p className="gs-muted">选中输入会保存为工程中的隐藏快照，并锁定为工具主输入；叠加图层仍需单独选择。其他专用工具可先导出新图层后运行。</p>}
  {stale&&!receipt&&<p role="alert">源图层已变化，请关闭面板并重新选择。</p>}
  {editing&&<p role="alert">编辑期间不能导出或准备分析，请先保存或取消编辑。</p>}
  {receipt&&<p role="status">{analysis?'已创建选择快照，正在加载输入。':'已导出新图层：'+name+' · '+receipt.selected_count+' 个要素'}</p>}
  {error&&<p role="alert" className="gs-error">{error}</p>}</div>
  <footer>{receipt?<><button onClick={()=>void onAccepted(receipt,!analysis)}>重新加载工程</button>{!analysis&&<button onClick={()=>void download('/v1/projects/'+project.id+'/layers/'+receipt.layer_id+'/content',name+'.geojson').catch((reason:any)=>setError(reason.message))}>下载 GeoJSON</button>}</>:<button disabled={busy||stale||editing||!group||!name.trim()||analysis&&!tool} onClick={()=>void submit()}>{busy?'正在保存…':analysis?'准备选中要素分析':'导出为新图层'}</button>}<button onClick={onClose}>关闭</button></footer>
 </section>;
}
