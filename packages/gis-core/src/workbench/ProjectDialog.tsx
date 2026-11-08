import { useFloatingWindow } from "./useFloatingWindow";
import React, { useEffect, useRef, useState } from 'react';
export function ProjectDialog({onCreate,onClose}:{onCreate:(name:string)=>Promise<void>;onClose:()=>void}) {
  const dialog=useRef<HTMLDialogElement>(null),input=useRef<HTMLInputElement>(null);
  const headerProps=useFloatingWindow(dialog);
  const [name,setName]=useState('新建 GIS 工程'),[busy,setBusy]=useState(false),[error,setError]=useState('');
  useEffect(()=>{dialog.current?.showModal();input.current?.select();return()=>dialog.current?.close();},[]);
  async function submit(event:React.FormEvent){event.preventDefault();if(busy||!name.trim())return;setBusy(true);setError('');try{await onCreate(name.trim());onClose();}catch(e:any){setError(e.message||'创建工程失败，请重试');setBusy(false);}}
  return <dialog ref={dialog} className="gs-project-dialog" aria-labelledby="gs-project-title" onCancel={event=>{event.preventDefault();if(!busy)onClose();}}><form className="gs-project-form" onSubmit={submit}><div {...headerProps} className={"gs-panel-header " + headerProps.className}><h2 id="gs-project-title">新建 GIS 工程</h2><button type="button" className="gs-panel-close" onClick={onClose} disabled={busy} aria-label="关闭新建工程">×</button></div><label>工程名称<input ref={input} aria-label="工程名称" value={name} onChange={e=>setName(e.target.value)} required maxLength={200} disabled={busy}/></label><p className="gs-muted">工程用于保存图层、地图视图和分析成果。</p>{error&&<p className="gs-error" role="alert">{error}</p>}<footer><button type="button" onClick={onClose} disabled={busy}>取消</button><button className="gs-primary" type="submit" disabled={busy||!name.trim()}>{busy?'正在创建…':'创建工程'}</button></footer></form></dialog>;
}
