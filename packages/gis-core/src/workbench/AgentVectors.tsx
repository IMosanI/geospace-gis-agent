import React,{useEffect,useRef,useState} from 'react';
import {api,type Project} from './api.ts';
import type {MapLinkPort} from './MapLinkPort.ts';

type Place={relation_id:number;name:string;division_code?:string;admin_level?:string;region?:string;bbox:number[]};
type Props={project:Project;contents:Record<string,any>;port:MapLinkPort|null;onAdded:(receipt:any)=>Promise<void>;map:()=>void};
const categories=[['boundary','行政区边界'],['districts','下级行政区'],['roads','道路'],['waterways','河流水系'],['water','水域面'],['buildings','建筑'],['poi','兴趣点 POI']];
const poiTypes=[['all','常用兴趣点'],['hospital','医院'],['school','学校'],['university','大学'],['food','餐饮'],['shop','商店'],['tourism','旅游'],['transport','公共交通'],['park','公园'],['pharmacy','药店'],['bank','银行']];
const geomNames:Record<string,string>={Point:'点',LineString:'线',MultiLineString:'多线',Polygon:'面',MultiPolygon:'多面'};
const extentText=(bbox:number[])=>bbox.map(v=>v.toFixed(5)).join('，');
function extentProblem(values:string[]){
 if(values.some(v=>!v.trim()||!Number.isFinite(Number(v))))return '请填写完整的四个边界坐标。';
 const [w,s,e,n]=values.map(Number);
 if(Math.max(Math.abs(w),Math.abs(e))>180||Math.max(Math.abs(s),Math.abs(n))>90)return '经度应在 ±180° 内，纬度应在 ±90° 内。';
 if(w>=e||s>=n)return '西界须小于东界，南界须小于北界。点或单线图层可改用当前地图范围。';
 if(e-w>4||n-s>4)return '范围过大，请放大地图后重新读取范围，或将宽度和高度缩小至 4° 以内。';
 return '';
}

export function AgentVectors({project,contents,port,onAdded,map}:Props){
 const [category,choose]=useState('boundary'),[poi,filter]=useState('all');
 const [place,type]=useState(''),[places,list]=useState<Place[]>([]),[selected,pick]=useState(0);
 const [level,selectLevel]=useState(''),[levels,setLevels]=useState<Record<string,number>>({});
 const [rect,rectangle]=useState(false),[extent,setExtent]=useState(['','','','']);
 const [busy,wait]=useState(''),[error,fail]=useState(''),[preview,show]=useState<any>(null);
 const [name,rename]=useState(''),[added,done]=useState(false);
 const [expires,setExpires]=useState(0),[expired,setExpired]=useState(false);
 const card=useRef<HTMLDivElement>(null);
 const controller=useRef<AbortController>();
 useEffect(()=>()=>controller.current?.abort(),[]);
 useEffect(()=>{
   if(!preview||added)return;
   card.current?.scrollIntoView?.({block:'nearest'});
   const timer=setTimeout(()=>setExpired(true),Math.max(0,expires-Date.now()));
   return ()=>clearTimeout(timer);
 },[preview,added,expires]);
 const current=places.find(p=>p.relation_id===selected);
 const boundary=category==='boundary'||category==='districts';
 const useBox=!boundary&&rect;
 const problem=useBox?extentProblem(extent):'';
 const valid=useBox?!problem:!!current;
 const reset=()=>{show(null);done(false);fail('');setExpired(false)};
 function cancel(){
   if(busy==='import')return;
   controller.current?.abort();controller.current=undefined;wait('');
 }
 function select(id:number){
   reset();pick(id);setLevels({});selectLevel('');
 }
 function fill(bbox:number[]){
   reset();setExtent(bbox.map(String));
 }
 function capture(){
   try{
     if(!port?.canvas)throw Error('请先打开并排地图，在二维地图中定位到所需范围。');
     fill(port.canvas.sample('viewport').view.extent);
   }catch(e:any){fail(e.message)}
 }
 async function run(action:'search'|'levels'|'preview'|'import'){
   if(controller.current)return;
   if(action==='import'&&Date.now()>=expires){setExpired(true);return}
   const ctrl=new AbortController();controller.current=ctrl;
   wait(action);fail('');
   try{
     if(action!=='import')reset();
     const body=action==='search'?{place}:action==='levels'?{parent_id:selected}:
       action==='import'?{preview_id:preview.preview_id,name:name.trim()}:
       {category,...(useBox?{bbox:extent.map(Number)}:{relation_id:selected}),
        ...(category==='districts'&&level?{admin_level:Number(level)}:{}),...(category==='poi'?{poi_type:poi}:{})};
     const reply=await api('POST','/v1/projects/'+project.id+'/vectors/'+(action==='levels'?'search':action),body,ctrl.signal,65000);
     if(ctrl.signal.aborted)return;
     if(action==='import'){
       done(true);
       try{await onAdded(reply)}catch{fail('图层已写入，但刷新失败，请重新打开工程查看。')}
       return;
     }
     if(action==='search'){
       list(reply.places);select(reply.places.length===1?reply.places[0].relation_id:0);
       if(!reply.places.length)fail('没有匹配的行政区。请尝试当地全名（含市、县或区）或区划代码。');
     }else if(action==='levels'){
       const counts:Record<string,number>={};
       for(const p of reply.places)if(p.admin_level)counts[p.admin_level]=(counts[p.admin_level]||0)+1;
       const ids=Object.keys(counts);
       setLevels(counts);selectLevel(ids.length===1?ids[0]:'');
       if(!Object.keys(counts).length)fail('未找到关联的下级行政区层级。');
     }else{
       setExpires(Date.now()+reply.expires_in_seconds*1000);show(reply);
       rename(reply.name);
     }
   }catch(e:any){
     if(!ctrl.signal.aborted){
       if(action==='import'&&e.status===410)setExpired(true);
       else fail(e.message);
     }
   }finally{if(controller.current===ctrl){controller.current=undefined;wait('')}}
 }
 const p=preview?.provenance;
 const points=category==='poi',lines=category==='roads'||category==='waterways';
 return <div className="ga-vectors">
   <h2>获取公开矢量数据</h2>
   <p>按地名或地图范围检索 OpenStreetMap。也可以在对话里说“把赣州市的区县边界加入工程”。</p>
   <fieldset disabled={!!busy}>
    <div className="ga-bar" aria-label="矢量类型">{categories.map(([key,label])=><button key={key} aria-pressed={category===key} onClick={()=>{if(category!==key){reset();choose(key)}}}>{label}</button>)}</div>
    <div className="ga-vector-scope">
     <div className="ga-row"><strong>查询范围</strong>{!boundary&&<>
      <button aria-pressed={!rect} onClick={()=>{if(rect){reset();rectangle(false)}}}>按行政区裁剪</button>
      <button aria-pressed={rect} onClick={()=>{if(!rect){reset();rectangle(true)}}}>矩形范围</button></>}
      {category==='poi'&&<label>POI 类型 <select value={poi} onChange={e=>{reset();filter(e.target.value)}}>{poiTypes.map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></label>}
     </div>
     {!useBox?<><form className="ga-row" onSubmit={e=>{e.preventDefault();void run('search')}}>
       <input aria-label="地名或区划代码" value={place} maxLength={80} onChange={e=>{type(e.target.value);list([]);select(0)}} placeholder="输入行政区全名或区划代码，如赣州市、360700"/>
       <button disabled={!place.trim()} type="submit">查找行政区</button>
     </form>
     {places.length>0&&<div className="ga-row">
       <select aria-label="行政区匹配结果" value={selected} onChange={e=>select(Number(e.target.value))}>
        {!current&&<option value={0}>发现 {places.length} 个同名结果，请选择</option>}
        {places.map(a=><option key={a.relation_id} value={a.relation_id}>{[a.name,a.division_code,places.length>1?a.region:'',places.length>1?'地图编号 '+a.relation_id:''].filter(Boolean).join(' · ')}</option>)}
       </select>
       {category==='districts'&&current&&<><button onClick={()=>void run('levels')}>查询下级层级</button>
         {Object.keys(levels).length>0&&<select aria-label="下级行政区层级" value={level} onChange={e=>{reset();selectLevel(e.target.value)}}>
           <option value="">全部已关联层级</option>{Object.entries(levels).map(([key,count])=><option key={key} value={key}>层级 {key} · {count} 个区域</option>)}</select>}</>}
     </div>}
     {current&&<small>WGS84 外包框　{extentText(current.bbox)}</small>}</>:
     <><div className="ga-row"><button onClick={capture}>读取当前地图范围</button>
      <select aria-label="使用图层外包框" value="" onChange={e=>{const d=contents[e.target.value]?.descriptor;if(d)fill(d.bbox)}}>
       <option value="">使用矢量图层外包框</option>
       {project.layers.filter(l=>contents[l.id]?.kind==='vector'&&contents[l.id]?.descriptor?.bbox?.length===4).map(l=><option value={l.id} key={l.id}>{l.name}</option>)}
      </select></div>
      <div className="ga-vector-ext">{['西界经度','南界纬度','东界经度','北界纬度'].map((label,i)=><label key={i}>{label}<input type="number" step="any" value={extent[i]} onChange={e=>{reset();setExtent(extent.map((v,k)=>k===i?e.target.value:v))}}/></label>)}</div>
      <small>使用 WGS84 十进制度。西、南、东、北分别对应范围的四条边。</small>
      {problem&&extent.some(Boolean)&&<p role="alert">{problem}</p>}</>}
    </div>
    <div className="ga-row">
     <button className="ga-vector-primary" disabled={!valid} onClick={()=>void run('preview')}>{preview?'重新预览':'预览数据'}</button>
     <small>仅向公开服务发送地名、范围与类别。密集要素请选局部范围。</small>
    </div>
    {preview&&<div className="ga-vector-card" ref={card}>
     <div className="ga-vector-result">
       {preview.sketch?.path&&<svg viewBox="0 0 320 188" role="img" aria-label="矢量几何预览">
         <path d={preview.sketch.path} stroke="currentColor" strokeWidth={points?3.2:1.15} strokeLinecap="round" fill={points||lines?'none':'currentColor'} fillOpacity=".16" fillRule="evenodd"/>
       </svg>}
       <div><b>{preview.feature_count.toLocaleString()} 个要素</b>
       <p>{preview.geometry_types.map((v:string)=>geomNames[v]||v).join('、')} · WGS84{preview.sketch?.sampled?' · 缩略图已抽样':''}</p>
       {Object.entries(preview.admin_levels).map(([k,v])=><span key={k}>层级 {k}（{String(v)}） </span>)}
       <p>{preview.sample_names.join('、')}</p>
       <small>数据时间　{new Date(p.osm_timestamps[0]||p.fetched_at).toLocaleString('zh-CN')}</small>
       <br/><small><a target="_blank" rel="noreferrer" href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors · ODbL</a></small></div>
     </div>
     {category==='districts'&&Object.keys(preview.admin_levels).length>1&&<p role="alert">包含多个层级，区域可能重叠。进行区县统计前请先查询下级层级并选取同一层级。</p>}
     <p>{p.note}{p.skipped_invalid>0?' 已跳过 '+p.skipped_invalid+' 个无效要素。':''}</p>
     <details><summary>字段与范围</summary><p>{preview.fields.join('、')}</p><p>{extentText(preview.bbox)}</p></details>
     <div className="ga-row"><input aria-label="新矢量图层名称" value={name} disabled={added} maxLength={100} onChange={e=>rename(e.target.value)}/>
       {added?<><strong role="status">已加入工程</strong><button onClick={map}>查看地图</button></>:
        expired?<><strong role="status">预览已失效</strong><button onClick={()=>void run('preview')}>刷新数据</button></>:
        <button className="ga-vector-primary" disabled={!name.trim()} onClick={()=>void run('import')}>加入当前工程</button>}
     </div>
     {!added&&!expired&&<small>预览最晚保留至 {new Date(expires).toLocaleTimeString('zh-CN')}。加入工程后可持续使用。</small>}
    </div>}
   </fieldset>
   {busy&&<div className="ga-row" role="status">{busy==='import'?'正在加入工程…':<>正在获取公开数据…<button onClick={cancel}>取消查询</button></>}</div>}
   {error&&<p role="alert">{error}</p>}
   {!preview&&<small><a target="_blank" rel="noreferrer" href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors · ODbL</a>　社区标绘供分析参考，行政区划请以官方发布为准。</small>}
 </div>
}
