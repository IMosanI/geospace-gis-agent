import { useFloatingWindow } from "./useFloatingWindow";
import React, { useEffect, useRef, useState } from 'react';
export function ProjectDialog({onCreate,onClose}:{onCreate:(name:string,tutorial?:string)=>Promise<void>;onClose:()=>void}) {
  const dialog=useRef<HTMLDialogElement>(null),input=useRef<HTMLInputElement>(null);
  const headerProps=useFloatingWindow(dialog);
  const [tutorial,setTutorial]=useState('');
  const [name,setName]=useState('新建 GIS 工程'),[busy,setBusy]=useState(false),[error,setError]=useState('');
  useEffect(()=>{dialog.current?.showModal();input.current?.select();return()=>dialog.current?.close();},[]);
  async function submit(event:React.FormEvent){event.preventDefault();if(busy||!name.trim())return;setBusy(true);setError('');try{await onCreate(name.trim(),tutorial);onClose();}catch(e:any){setError(e.message||'创建工程失败，请重试');setBusy(false);}}
  return <dialog ref={dialog} className="gs-project-dialog" aria-labelledby="gs-project-title" onCancel={event=>{event.preventDefault();if(!busy)onClose();}}><form className="gs-project-form" onSubmit={submit}><div {...headerProps} className={"gs-panel-header " + headerProps.className}><h2 id="gs-project-title">新建 GIS 工程</h2><button type="button" className="gs-panel-close" onClick={onClose} disabled={busy} aria-label="关闭新建工程">×</button></div><label>工程名称<input ref={input} aria-label="工程名称" value={name} onChange={e=>setName(e.target.value)} required maxLength={200} disabled={busy}/></label><label>起始内容
      <select aria-label="起始内容" value={tutorial} disabled={busy} onChange={e=>{
        const kind=e.target.value;
        if(['新建 GIS 工程','教学 · 水体提取','教学 · 点缓冲区'].includes(name))
          setName(kind==='water'?'教学 · 水体提取':kind==='buffer'?'教学 · 点缓冲区':'新建 GIS 工程');
        setTutorial(kind);
      }}>
        <option value="">空白工程</option>
        <option value="water">水体提取 · MNDWI → Otsu</option>
        <option value="buffer">六个样点 · 100 米缓冲区</option>
      </select>
    </label>
    <p className="gs-muted">{tutorial?'使用合成教学数据，创建后自动运行 GIS 分析。结果仅供练习。':'工程用于保存图层、地图视图和分析成果。'}</p>{error&&<p className="gs-error" role="alert">{error}</p>}<footer><button type="button" onClick={onClose} disabled={busy}>取消</button><button className="gs-primary" type="submit" disabled={busy||!name.trim()}>{busy?'正在创建…':'创建工程'}</button></footer></form></dialog>;
}
