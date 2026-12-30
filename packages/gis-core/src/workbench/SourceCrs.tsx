import React,{useEffect,useState} from 'react';
import {api} from './api.ts';
import {catalogPath} from './crsCatalog.mjs';
import {CommonCrs,CrsName,crsName,crsSearch} from './crsNames.tsx';

export function SourceCrs({value,onChange,bounds,disabled}:{value:string;onChange:(code:string)=>void;bounds?:number[];disabled:boolean}){
  const [search,setSearch]=useState(''),[items,setItems]=useState<any[]>([]),[note,setNote]=useState('');
  function select(code:string){setSearch('');onChange(code);}
  useEffect(()=>{
    const query=crsSearch(search);
    setItems([]);setNote('');
    if(!query)return;
    const abort=new AbortController();
    const timer=setTimeout(async()=>{
      setNote('正在查询本地坐标系…');
      try{
        const result=await Promise.all(['geographic','projected'].map(kind=>api('GET',catalogPath(kind,kind==='geographic'&&/^cgcs2000$/i.test(query)?'4490':query),undefined,abort.signal)));
        if(abort.signal.aborted)return;
        const hits=result.flatMap(r=>r.items);
        setItems(hits);setNote(!hits.length?'没有匹配项，请检查名称或带号。':result.some(r=>r.total>r.items.length)?'可输入带号或中央经线缩小范围。':'');
      }catch{if(!abort.signal.aborted)setNote('坐标系目录暂时不可用，请重试。');}
    },200);
    return ()=>{clearTimeout(timer);abort.abort();};
  },[search]);
  return <fieldset className="gs-source-crs"><legend>选择源坐标系 · {value?<CrsName code={value}/>:'待确认'}</legend>
    {bounds?.length===4&&<small>原始范围　X {bounds[0].toFixed(4)} ～ {bounds[2].toFixed(4)}<br/>　　　　　Y {bounds[1].toFixed(4)} ～ {bounds[3].toFixed(4)}</small>}
    <p className="gs-muted">请按数据来源选择。仅凭坐标范围无法区分 WGS84 和 CGCS2000。</p>
    <CommonCrs value={value} choose={select} disabled={disabled}/>
    <input aria-label="搜索源坐标系" disabled={disabled} placeholder="搜索名称，如 CGCS2000 高斯、UTM 48N" value={search} onChange={e=>{onChange('');setSearch(e.target.value);}}/>
    {note&&<small role="status">{note}</small>}
    {items.length>0&&<div className="gs-crs-options">{items.map(item=><button type="button" key={item.code} onClick={()=>select(item.code)} disabled={disabled}>{crsName(item.code,item.name)}</button>)}</div>}
  </fieldset>;
}
