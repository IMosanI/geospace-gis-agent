import {useDockedPanel} from './WorkspaceViews';
import React,{useEffect,useRef,useState} from 'react';
import {api} from './api';
import {useFloatingWindow} from './useFloatingWindow';

export function stacBounds(text:string){
 const pieces=text.split(/[,，]/),value=pieces.map(part=>Number(part.trim()));
 if(pieces.length!==4||pieces.some(part=>!part.trim())||!value.every(Number.isFinite)||value[0]<-180||value[2]>180||value[1]<-85||value[3]>85||value[0]>=value[2]||value[1]>=value[3])throw new Error('范围格式：西,南,东,北，使用 WGS84 经度纬度，且西<东、南<北');
 return value;
}
function pixelAsset(asset:any){return Boolean(asset.url)&&!((asset.roles||[]).some((role:string)=>['thumbnail','overview'].includes(role))&&!(asset.roles||[]).includes('data'))&&(/tiff|geotiff|octet-stream/i.test(asset.media_type||'')||/[.]tiff?$/i.test(asset.url||''));}
function stacError(error:any){
 const message=error?.message||'STAC 请求失败';
 if(/incompatible grids|resampling is required/i.test(message))return '所选资源的网格或坐标系不一致，请选择同分辨率波段（例如 red 与 nir）。';
 if(/exceeds.*(budget|limit)|time limit/i.test(message))return '本次读取超出像元、传输或时间预算，请缩小范围后重试。';
 if(/does not intersect/i.test(message))return '当前范围与这景影像不相交，请调整范围或选择其他影像。';
 if(/strong ETag|exact HTTP byte ranges/i.test(message))return '影像服务不支持稳定的按需读取，请选择支持字节范围与 ETag 的 TIFF/COG 数据源。';
 if(/asset changed during import/i.test(message))return '读取期间远端影像发生变化，请重新检索并导入。';
 if(/host.*(allowed|allowlist)|allowlist/i.test(message))return '该数据主机未获 GIS 服务允许，请先在服务端配置公共数据源。';
 return message;
}

export function StacDialog({projectId,onClose,onImported}:{projectId:string;onClose:()=>void;onImported:(receipt:any)=>Promise<void>}){
 const docked=useDockedPanel();
 const Surface=docked?'section':'dialog';
 const dialog=useRef<HTMLDialogElement>(null),header=useFloatingWindow(dialog),lifetime=useRef<AbortController|null>(null),alive=useRef(false);
 const [endpoint,setEndpoint]=useState('https://earth-search.aws.element84.com/v1'),[collection,setCollection]=useState('sentinel-2-l2a');
 const [bounds,setBounds]=useState('114,22.5,114.02,22.52'),[start,setStart]=useState('2024-01-01'),[end,setEnd]=useState('2024-02-01');
 const [items,setItems]=useState<any[]>([]),[selected,setSelected]=useState(''),[keys,setKeys]=useState<string[]>([]),[name,setName]=useState('');
 const [busy,setBusy]=useState('loading'),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const retry=useRef<{fingerprint:string;key:string}|null>(null),item=items.find(value=>value.id===selected);
 function choose(value:any){setSelected(value?.id||'');const candidates=value?.assets?.filter(pixelAsset)||[];const preferred=['red','nir'].filter(key=>candidates.some((asset:any)=>asset.key===key));setKeys(preferred.length?preferred:candidates.slice(0,1).map((asset:any)=>asset.key));setName(value?(value.item_id+' · 像元').slice(0,200):'');setNotice('');}
 useEffect(()=>{alive.current=true;const abort=new AbortController();lifetime.current=abort;if(!docked)dialog.current?.showModal();
  api('GET','/v1/projects/'+projectId+'/stac/items',undefined,abort.signal,15000).then(reply=>{if(!alive.current)return;setItems(reply.items);choose(reply.items[0]);}).catch(e=>{if(alive.current&&!abort.signal.aborted)setError(e.message);}).finally(()=>{if(alive.current)setBusy('');});
  return()=>{alive.current=false;abort.abort();if(!docked)dialog.current?.close();};
 },[projectId]);
 async function search(event:React.FormEvent){event.preventDefault();if(busy)return;setError('');setNotice('');
  try{const bbox=stacBounds(bounds);if(!start||!end||start>end)throw new Error('请选择有效的开始、结束日期');setBusy('search');
   const result=await api('POST','/v1/projects/'+projectId+'/stac/search',{endpoint:endpoint.trim(),collection:collection.trim(),bbox,datetime:start+'T00:00:00Z/'+end+'T23:59:59Z',limit:8},lifetime.current!.signal,75000);
   if(!alive.current)return;setItems(result.items);choose(result.items[0]);setNotice(result.items.length?'找到 '+result.items.length+' 景影像'+(result.truncated?'，可缩短日期继续筛选。':'。'):'该范围和日期内没有影像，请调整条件。');
  }catch(e:any){if(alive.current)setError(stacError(e));}finally{if(alive.current)setBusy('');}
 }
 async function importPixels(event:React.FormEvent){event.preventDefault();if(busy||!item)return;setError('');setNotice('');
  try{const bbox=stacBounds(bounds);if(!keys.length||keys.length>4||!name.trim())throw new Error('请填写图层名称，并选择 1–4 个像元资源');
   const body={name:name.trim(),asset_keys:keys,bbox},fingerprint=JSON.stringify([item.id,body]);if(retry.current?.fingerprint!==fingerprint)retry.current={fingerprint,key:crypto.randomUUID()};setBusy('import');
   const receipt=await api('POST','/v1/projects/'+projectId+'/stac/'+item.id+'/import',{...body,request_key:retry.current.key},lifetime.current!.signal,90000);
   if(!alive.current)return;await onImported(receipt);if(!alive.current)return;
   setNotice('已添加 '+receipt.descriptor.width+' × '+receipt.descriptor.height+' 像元 / '+receipt.descriptor.count+' 波段：'+receipt.descriptor.name+'。可关闭窗口进行栅格分析。');
  }catch(e:any){if(alive.current)setError(stacError(e));}finally{if(alive.current)setBusy('');}
 }
 const assets=item?.assets?.filter(pixelAsset)||[];
 return <Surface ref={dialog} role={docked?'region':undefined} data-workspace-panel={docked||undefined} className="gs-stac-dialog" aria-labelledby="gs-stac-title" onCancel={event=>{event.preventDefault();onClose();}}>
  <div {...header} className={'gs-panel-header '+(header.className||'')}><h2 id="gs-stac-title">STAC 遥感影像</h2>{!docked&&<button className="gs-panel-close" aria-label="关闭STAC遥感影像" onClick={onClose}>×</button>}</div>
  <div className="gs-stac-body"><form onSubmit={search}><h3>检索影像</h3><label>STAC 服务地址<input aria-label="STAC服务地址" type="url" value={endpoint} onChange={e=>setEndpoint(e.target.value)} required maxLength={2048} disabled={!!busy}/></label><label>数据集合<input aria-label="STAC数据集合" value={collection} onChange={e=>setCollection(e.target.value)} required maxLength={128} disabled={!!busy}/></label><div className="gs-stac-dates"><label>开始日期<input aria-label="STAC开始日期" type="date" value={start} onChange={e=>setStart(e.target.value)} required disabled={!!busy}/></label><label>结束日期<input aria-label="STAC结束日期" type="date" value={end} onChange={e=>setEnd(e.target.value)} required disabled={!!busy}/></label></div><label>检索与像元范围（WGS84）<input aria-label="STAC范围" value={bounds} onChange={e=>setBounds(e.target.value)} placeholder="西,南,东,北" disabled={!!busy} required/></label><p className="gs-muted">示例范围位于香港。先以小范围验证；范围越大，读取像元越多。当前服务只访问允许的公共 HTTPS 数据源。</p><button className="gs-primary" disabled={!!busy}>{busy==='search'?'正在检索…':'检索影像'}</button></form>
  <form onSubmit={importPixels}><h3>添加像元图层</h3><label>影像<select aria-label="STAC影像" value={selected} onChange={e=>choose(items.find(value=>value.id===e.target.value))} disabled={!!busy||!items.length}><option value="">选择影像</option>{items.map(value=><option key={value.id} value={value.id}>{value.item_id}</option>)}</select></label>{item&&<p className="gs-muted">{item.datetime||item.start_datetime||'时间未声明'} · 云量 {item.cloud_cover??'未知'}{item.cloud_cover!==null&&item.cloud_cover!==undefined?'%':''}</p>}<label>图层名称<input aria-label="STAC图层名称" value={name} onChange={e=>setName(e.target.value)} required maxLength={200} disabled={!!busy}/></label><fieldset disabled={!!busy}><legend>像元资源（按选择顺序组成波段）</legend>{assets.map((asset:any)=><label className="gs-stac-asset" key={asset.key}><input type="checkbox" aria-label={'STAC波段 '+asset.key} checked={keys.includes(asset.key)} disabled={!keys.includes(asset.key)&&keys.length>=4} onChange={e=>setKeys(old=>e.target.checked?[...old,asset.key]:old.filter(key=>key!==asset.key))}/><span>{asset.key}{keys.includes(asset.key)?' · 波段 '+(keys.indexOf(asset.key)+1):''}<small>{asset.title||asset.common_name||asset.media_type}</small></span></label>)}{!assets.length&&<p className="gs-muted">检索后选择影像，可用 TIFF/COG 像元资源将显示在这里。</p>}</fieldset><p className="gs-muted">保留 NoData、缩放和偏移；缩略图不作分析输入。多资源需网格一致，超出像元预算请缩小范围。NDVI 请选择同分辨率红光和近红外波段；云量不等同像元云掩膜。</p><button className="gs-primary" disabled={!!busy||!item||!keys.length}>{busy==='import'?'正在读取像元…':'读取范围并添加图层'}</button></form></div>
  {busy==='loading'&&<p role="status">正在读取工程影像目录…</p>}{error&&<p className="gs-error" role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 </Surface>;
}
