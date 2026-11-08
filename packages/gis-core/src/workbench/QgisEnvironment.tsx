import React, {useEffect, useRef, useState} from 'react';
import {api} from './api.ts';

export function QgisEnvironment({onChanged}: {onChanged?:()=>void}) {
  const [open,setOpen]=useState(false),[value,setValue]=useState<any>(null),[path,setPath]=useState('');
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const controller=useRef<AbortController|null>(null);
  useEffect(()=>()=>controller.current?.abort(),[]);
  async function request(save=false,automatic=false){
    controller.current?.abort();const abort=new AbortController();controller.current=abort;setBusy(true);setError('');
    try{
      const result=await api(save?'POST':'GET',save?'/v1/providers/qgis/environment':'/v1/providers/qgis/status',save?{path:automatic?null:path.trim()}:undefined,abort.signal,30000);
      if(abort.signal.aborted)return;setValue(result);setPath(result.configured_path||result.path||'');if(save)onChanged?.();
    }catch(e:any){if(!abort.signal.aborted)setError(e.message);}
    finally{if(!abort.signal.aborted)setBusy(false);}
  }
  return <div className="gs-qgis-environment"><button aria-expanded={open} onClick={()=>{setOpen(!open);if(!open)void request();}}>QGIS 环境与路径</button>{open&&<div>
    <p role="status">{busy?'正在检查本机 QGIS Processing…':value?.message||'检测本机安装，或指定 qgis_process 路径。'}</p>
    {value?.available&&<p>QGIS {value.version} · {value.algorithm_count} 项本机算法</p>}
    <p className="gs-muted">检测 GIS 服务所在电脑的安装。无需上传或复制整个 QGIS 目录。</p>
    {value?.candidates?.length>0&&<label>检测到的安装<select aria-label="选择本机QGIS安装" value={value.candidates.includes(path)?path:''} onChange={e=>setPath(e.target.value)}><option value="">请选择安装</option>{value.candidates.map((candidate:string)=><option key={candidate} value={candidate}>{candidate}</option>)}</select></label>}
    <label>可执行文件或官方启动脚本<input aria-label="QGIS可执行文件路径" value={path} onChange={e=>setPath(e.target.value)} placeholder="例如 C:/Program Files/QGIS/bin/qgis_process-qgis.bat"/></label>
    {error&&<p role="alert" className="gs-error">{error}</p>}
    <div className="gs-connection-actions"><button disabled={busy} onClick={()=>void request()}>重新检测</button><button disabled={busy||!path.trim()} onClick={()=>void request(true)}>验证并使用此路径</button><button disabled={busy} onClick={()=>void request(true,true)}>恢复自动检测</button></div>
  </div>}</div>;
}
