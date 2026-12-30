import React,{useEffect,useRef,useState} from 'react';
import {api} from './api';
import {useFloatingWindow} from './useFloatingWindow';
import {catalogPath,normalizeCrsCode,PAGE_SIZE,browserUnsupportedReason,validateBrowserCrs} from './crsCatalog.mjs';
import {CommonCrs,crsName,crsSearch,CrsName} from './crsNames';
import css from './crsCatalog.css';
export function CrsDialog({current,onApply,onClose}:{current:string;onApply:(code:string)=>Promise<void>;onClose:()=>void}) {
 const dialog=useRef<HTMLDialogElement>(null);const headerProps=useFloatingWindow(dialog);
 const [code,setCode]=useState(current),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [kind,setKind]=useState('geographic'),[search,setSearch]=useState(''),[offset,setOffset]=useState(0),[catalog,setCatalog]=useState<any>(null),[loading,setLoading]=useState(false),[catalogError,setCatalogError]=useState(''),[info,setInfo]=useState<any>(null);
 const kindChosen=useRef(false);
 useEffect(()=>{dialog.current?.showModal();return()=>dialog.current?.close();},[]);
 useEffect(()=>{const abort=new AbortController();api('GET','/v1/crs/'+current,undefined,abort.signal).then(value=>{if(!kindChosen.current)setKind(value.geographic?'geographic':'projected');}).catch(()=>{});return()=>abort.abort();},[current]);
 useEffect(()=>{const abort=new AbortController();setLoading(true);setCatalogError('');const timer=setTimeout(()=>api('GET',catalogPath(kind,kind==='geographic'&&/^cgcs2000$/i.test(crsSearch(search))?'4490':crsSearch(search),offset),undefined,abort.signal).then(value=>{if(!abort.signal.aborted)setCatalog({...value,items:[...value.items].sort((a:any,b:any)=>Number(b.code===code)-Number(a.code===code))});}).catch(e=>{if(!abort.signal.aborted)setCatalogError(e.message);}).finally(()=>{if(!abort.signal.aborted)setLoading(false);}),180);return()=>{clearTimeout(timer);abort.abort();};},[kind,search,offset]);
 useEffect(()=>{const abort=new AbortController();setInfo(null);const normalized=normalizeCrsCode(code);if(!/^EPSG:[0-9]{4,6}$/.test(normalized))return;api('GET','/v1/crs/'+normalized,undefined,abort.signal).then(value=>{if(!abort.signal.aborted&&value.code===normalized)setInfo(value);}).catch(()=>{});return()=>abort.abort();},[code]);
 async function submit(event:React.FormEvent){event.preventDefault();if(busy)return;setBusy(true);setError('');try{const normalized=normalizeCrsCode(code);validateBrowserCrs(await api('GET','/v1/crs/'+normalized));await onApply(normalized);onClose();}catch(e:any){setError(e.message||'坐标系不可用');setBusy(false);}}
 function changeKind(value:string){kindChosen.current=true;setKind(value);setOffset(0);setCatalog(null);}
 return <dialog ref={dialog} className="gs-project-dialog gs-crs-dialog" aria-label="地图显示坐标系" onCancel={event=>{event.preventDefault();if(!busy)onClose();}}><style>{css}</style><form className="gs-project-form" onSubmit={submit}>
 <div {...headerProps} className={"gs-panel-header " + headerProps.className}><h2>地图显示坐标系</h2><button className="gs-panel-close" type="button" onClick={onClose} disabled={busy} aria-label="关闭坐标系设置">×</button></div>
 <p className="gs-muted">当前工程：<CrsName code={current}/></p>
 <CommonCrs value={code} disabled={busy} choose={value=>{setCode(value);setSearch('');changeKind(value==='EPSG:3857'?'projected':'geographic');setError('');}}/>
 <div className="gs-crs-kinds" role="group" aria-label="坐标系类型">{[['geographic','地理坐标系'],['projected','投影坐标系']].map(([value,label])=><button type="button" key={value} aria-pressed={kind===value} onClick={()=>changeKind(value)} disabled={busy}>{label}</button>)}</div>
 <label>搜索坐标系<input aria-label="搜索坐标系名称" value={search} onChange={e=>{const text=e.target.value;setSearch(text);setOffset(0);if(/utm|高斯|中央经线|墨卡托|带号/i.test(text))changeKind('projected');}} placeholder="如 WGS84、CGCS2000 / 高斯、UTM 48N" disabled={busy}/></label>
 <div className="gs-crs-results" aria-busy={loading}>{loading?<p role="status">正在查询本地目录…</p>:catalogError?<p role="alert" className="gs-error">{catalogError}</p>:catalog?.items.map((item:any)=><button className="gs-crs-result" type="button" key={item.code} aria-pressed={normalizeCrsCode(code)===item.code} disabled={busy||!!browserUnsupportedReason(item)} onClick={()=>{setCode(item.code);setError('');}}><strong>{item.common?'常用 · ':''}{crsName(item.code,item.name)}</strong><span>单位：{item.units==='degree'?'度':item.units==='metre'?'米':item.units}</span><span>适用范围：{item.areaName||'未指定'}</span>{browserUnsupportedReason(item)&&<span>{browserUnsupportedReason(item)}</span>}</button>)}{!loading&&!catalogError&&catalog?.total===0&&<p>没有匹配的二维坐标系。</p>}</div>
 <div className="gs-crs-pagination"><button type="button" disabled={busy||loading||offset===0} onClick={()=>setOffset(Math.max(0,offset-PAGE_SIZE))}>上一页</button><span>{catalog?catalog.total+' 个 · '+(Math.floor(offset/PAGE_SIZE)+1)+'/'+Math.max(1,Math.ceil(catalog.total/PAGE_SIZE))+' 页':''}</span><button type="button" disabled={busy||loading||!catalog||offset+PAGE_SIZE>=catalog.total} onClick={()=>setOffset(offset+PAGE_SIZE)}>下一页</button></div>
 <p>已选坐标系　<strong>{info?crsName(info.code,info.name):<CrsName code={code}/>}</strong></p>
 <p className="gs-muted">地图按所选坐标系重新显示；源数据坐标系与分析单位独立。支持二维地理与投影坐标系。</p>{error&&<p className="gs-error" role="alert">{error}</p>}<footer><button type="button" onClick={onClose} disabled={busy}>取消</button><button type="submit" className="gs-primary" disabled={busy}>{busy?'正在应用…':'应用坐标系'}</button></footer></form></dialog>;
}
