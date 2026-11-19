import React,{useEffect,useRef,useState} from 'react';
import {cellType,parseCell} from './attributeEditing.mjs';
import {formatAttribute} from './attributeTable.mjs';

export function AttributeCell({value,index,field,resourceKey,disabled,onEdit,selected,advance,focusRequest,onFocusRequestHandled}:any){
 const [draft,setDraft]=useState<any>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),alive=useRef(true);
 const cell=useRef<HTMLTableCellElement>(null),input=useRef<HTMLInputElement|HTMLSelectElement|null>(null),typeControl=useRef<HTMLSelectElement>(null),seen=useRef<any>(null),saving=useRef(false);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 useEffect(()=>{setDraft(null);setError('');},[resourceKey,field,index]);
 function begin(){if(disabled||!onEdit||busy)return;setDraft({type:cellType(value),text:typeof value==='object'&&value!==null?JSON.stringify(value):value==null?'':String(value),resourceKey});setError('');}
 useEffect(()=>{
  if(!focusRequest||focusRequest===seen.current||disabled||busy)return;
  seen.current=focusRequest;
  begin();
  onFocusRequestHandled?.();
 },[focusRequest,disabled,busy,resourceKey]);
 useEffect(()=>{
  if(draft&&!busy&&(document.activeElement===cell.current||!cell.current?.contains(document.activeElement)))(input.current||typeControl.current)?.focus();
 },[Boolean(draft),busy]);
 function cancel(){setDraft(null);setError('');cell.current?.focus();}
 async function save(direction?:number){
  if(!draft||saving.current||disabled)return;
  if(draft.resourceKey!==resourceKey){setError('图层已变化，请重新编辑');return;}
  try{
   const next=parseCell(draft.type,draft.text);saving.current=true;setBusy(true);setError('');
   await onEdit({operation:'cell',index,field,value:next});
   if(alive.current){setDraft(null);if(!direction||!advance?.(index,field,direction))cell.current?.focus();}
  }catch(reason:any){if(alive.current)setError(reason.message);}finally{saving.current=false;if(alive.current)setBusy(false);}
 }
 const text=formatAttribute(value);
 return <td ref={cell} title={draft?undefined:text} data-attribute-field={field} aria-label={'原始要素 '+(index+1)+' 字段 '+field} tabIndex={onEdit?0:undefined} aria-disabled={disabled||undefined} onDoubleClick={event=>{event.stopPropagation();begin();}} onClick={event=>{if(draft||onEdit&&selected&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey)event.stopPropagation();}} onKeyDown={event=>{
  if(event.nativeEvent.isComposing)return;
  if(!draft&&event.key==='Enter'){event.stopPropagation();begin();}
  else if(draft&&event.key==='Escape'&&!busy){event.stopPropagation();cancel();}
  else if(draft&&(event.key==='Tab'||event.key==='Enter'&&event.target===input.current)){
   event.preventDefault();event.stopPropagation();void save(event.key==='Tab'?(event.shiftKey?-1:1):undefined);
  }
 }}>
  {draft?<div data-cell-editor className="gs-cell-editor" onClick={e=>e.stopPropagation()}>
   <select ref={typeControl} title="值类型" aria-label="单元格值类型" disabled={busy} value={draft.type} onChange={e=>setDraft({...draft,type:e.target.value,text:e.target.value==='boolean'?'false':draft.text})}><option value="string">文本</option><option value="number">数值</option><option value="boolean">布尔值</option><option value="null">NULL</option><option value="json">JSON</option></select>
   {draft.type!=='null'&&(draft.type==='boolean'?<select ref={node=>{input.current=node;}} aria-label="单元格新值" disabled={busy} value={draft.text} onChange={e=>setDraft({...draft,text:e.target.value})}><option value="true">true</option><option value="false">false</option></select>:<input ref={node=>{input.current=node;}} aria-label="单元格新值" disabled={busy} value={draft.text} onChange={e=>setDraft({...draft,text:e.target.value})}/>)}
   <button aria-label="保存单元格" disabled={busy||disabled} onClick={()=>void save()}>✓</button><button aria-label="取消单元格编辑" disabled={busy} onClick={cancel}>×</button>{error&&<span role="alert">{error}</span>}
  </div>:text}
 </td>;
}
