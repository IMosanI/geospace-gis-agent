import React,{useEffect,useRef,useState} from 'react';
import {api,type Project} from './api.ts';

const kinds={series:'多时相矩阵',locator:'研究区与放大图',change:'变化图',rank:'分区排序',matrix:'等级转移矩阵',flow:'桑基图',density:'核密度图'};
const themes={RSEI:'生态质量',NDVI:'植被',NDWI:'水体',DEM:'高程',landcover:'地类',temperature:'温度',precipitation:'降水',trend:'趋势',custom:'通用'};
const names:Record<string,string>={north:'指北针',scale:'比例尺',legend:'色带',chart:'统计图',country:'大区定位',province:'省域定位',zoom:'放大图'};
type Rect=[number,number,number,number];
const opts=(items:Record<string,string>)=>Object.entries(items).map(([id,v])=><option value={id} key={id}>{v}</option>);
function save(blob:Blob,file:string){
 const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=file;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000)
}
export function PublicationStudio({project,contents,incoming,active}:{project:Project;contents:Record<string,any>;incoming?:any;active:boolean}){
 const key='gs:plate:'+project.id;
 const raster=project.layers.filter(l=>l.resource.kind==='raster'||contents[l.id]?.kind==='raster');
 const areas=project.layers.filter(l=>contents[l.id]?.kind==='vector'||l.resource.kind==='dataset');
 const year=(id:string)=>{const name=project.layers.find(l=>l.id===id)?.name||'';return name.match(/(?:19|20)\d\d/)?.[0]||name};
 const initial=()=>{
  if(incoming?.project_id===project.id){const v=incoming.recipe;return {...v,labels:v.labels?.length?v.labels:v.layers.map(year)}}
  try{const saved=JSON.parse(localStorage.getItem(key)||'null');if(saved?.layers)return saved}catch{}
  const series=raster.filter(l=>/RSEI/i.test(l.name)&&/(?:19|20)\d\d/.test(l.name)).sort((a,b)=>year(a.id).localeCompare(year(b.id)));
  const layers=(series.length?series:raster).slice(0,9).map(l=>l.id);
  return {kind:'series',theme:series.length?'RSEI':'custom',columns:3,width:180,boxes:{},layers,labels:layers.map(year),field:'name',zoom:[.5,.5]}
 };
 const [spec,set]=useState<any>(initial),[proof,show]=useState<any>(),[error,fail]=useState(''),[waiting,wait]=useState(false);
 const [edit,toggle]=useState(false),[focus,select]=useState(''),[snap,align]=useState(true),[dpi,quality]=useState(300);
 const history=useRef<any[]>([]),canvas=useRef<HTMLDivElement>(null),drag=useRef<any>();
 const [moving,move]=useState<Rect>();
 const url='/v1/projects/'+project.id+'/publication';
 function update(patch:any,reset=false){
  history.current=[...history.current.slice(-29),spec];
  set({...spec,...patch,...(reset?{boxes:{}}:{})});if(reset)select('');fail('')
 }
 useEffect(()=>{
  if(!active||!spec.layers.length){show(null);return}
  const job=new AbortController();wait(true);fail('');
  const timer=setTimeout(async()=>{
   try{
    const result=await api('POST',url,{...spec,dpi:120,fmt:'proof'},job.signal,120000);
    if(!job.signal.aborted){show(result);try{localStorage.setItem(key,JSON.stringify(result.recipe))}catch{}}
   }catch(e:any){if(!job.signal.aborted)fail(e.message)}
   finally{if(!job.signal.aborted)wait(false)}
  },350);
  return ()=>{clearTimeout(timer);job.abort()}
 },[spec,active,project.id,project.revision]);
 const [saving,busy]=useState(false),[exportError,warn]=useState('');
 async function download(fmt:string){
  busy(true);warn('');
  try{
   const {image,...meta}=proof;
   if(fmt==='json')save(new Blob([JSON.stringify(meta,null,2)],{type:'application/json'}),'GeoSpace-plate.json');
   else{
    const res=await api('POST',url,{...proof.recipe,dpi,fmt},undefined,180000);
    save(new Blob([Uint8Array.from(atob(res.image),c=>c.charCodeAt(0))]),'GeoSpace-'+spec.kind+'.'+fmt)
   }
  }catch(e:any){warn(e.message)}finally{busy(false)}
 }
 const boxes:Record<string,Rect>=proof?.boxes||{};
 const rect=boxes[focus];
 const label=(id:string)=>names[id]||'地图 '+(+id.slice(3)+1);
 function place(id:string,r:Rect){update({boxes:{...spec.boxes,[id]:r}})}
 function start(e:React.PointerEvent,id:string){
  const sheet=canvas.current!.getBoundingClientRect();
  drag.current={x:e.clientX,y:e.clientY,id,k:spec.width/sheet.width};
  e.currentTarget.setPointerCapture(e.pointerId);select(id)
 }
 function translate(e:React.PointerEvent){
  const d=drag.current;if(!d)return;
  const [x,y,w,h]=boxes[d.id];
  const nearest=(n:number,side:number,max:number,idx:number)=>{
   const other=Object.entries(boxes).filter(([id])=>id!==d.id).flatMap(([,r])=>[r[idx],r[idx]+r[idx+2]]);
   const coord=[0,max/2,max,...other].flatMap(a=>[a,a-side,a-side/2]).find(a=>Math.abs(n-a)<1.1);
   return Math.max(0,Math.min(max-side,+(snap?(coord??Math.round(n)):n).toFixed(2)))
  };
  move([nearest(x+(e.clientX-d.x)*d.k,w,spec.width,0),nearest(y+(e.clientY-d.y)*d.k,h,proof.height,1),w,h])
 }
 const zone=(field:string,title:string)=><label>{title}<select aria-label={title} value={spec[field]||''} onChange={e=>update({[field]:e.target.value||null,versions:null})}>
 <option value="">未选择</option>{areas.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</select></label>;
 const geo=['series','locator','change'].includes(spec.kind);
 return <div className="gs-studio">
 <div className="gs-studio-settings">
 <fieldset><legend>图版设计</legend>
 <div className="gs-studio-pair"><label>图版类型<select aria-label="图版类型" value={spec.kind} onChange={e=>update({kind:e.target.value,companion:null,limits:null,height:null},true)}>{opts(kinds)}</select></label>
 <label>指标与配色<select aria-label="指标与配色" value={spec.theme} onChange={e=>update({theme:e.target.value,limits:null,breaks:[]})}>{Object.keys(themes).map(k=><option key={k} value={k}>{k} · {themes[k as keyof typeof themes]}</option>)}</select></label></div>
 <div className="gs-studio-pair"><label>宽度 mm<input type="number" min="85" max="240" value={spec.width} onChange={e=>update({width:+e.target.value},true)}/></label>
 <label>主版高度 mm<input type="number" min="55" max="300" value={spec.height||''} placeholder="自适应" onChange={e=>update({height:+e.target.value||null},true)}/></label></div>
 {spec.kind==='series'&&<div className="gs-studio-row">{[1,2,3].map(i=><button key={i} aria-pressed={i===spec.columns} onClick={()=>update({columns:i},true)}>{i} 列</button>)}</div>}
 {['series','change'].includes(spec.kind)&&<label>图下混排<select aria-label="图下混排" value={spec.companion||''} onChange={e=>update({companion:e.target.value||null},true)}>{opts({'':'无',rank:'分区排序',matrix:'等级转移',density:'核密度'})}</select></label>}
 {geo&&<label>色标单位<input maxLength={25} value={spec.unit||''} onChange={e=>update({unit:e.target.value})}/></label>}
 {geo&&spec.theme!=='landcover'&&<div className="gs-studio-pair">{['色域下限','色域上限'].map((t,i)=><label key={i}>{t}<input type="number" step="any" placeholder="全期自动" value={spec.limits?.[i]??''} onChange={e=>{const v=[...(spec.limits||[0,1])];v[i]=+e.target.value;if(spec.kind==='change'||spec.theme==='trend')v[1-i]=-v[i];update({limits:e.target.value?v:null})}}/></label>)}</div>}
 {(['flow','matrix'].includes(spec.kind)||spec.companion==='matrix')&&<label>分界点 · 左闭右开<input key={spec.theme+spec.kind} defaultValue={spec.breaks?.join(',')} placeholder="RSEI 默认 0.2,0.4,0.6,0.8" onBlur={e=>update({breaks:e.target.value.trim()?e.target.value.split(/[,， ]+/).map(Number):[]})}/></label>}
 </fieldset>
 <fieldset><legend>时相与边界 · 第一波段</legend>
 <small>按先后排列，所有选中时相共同有效。定位图显示第一期。</small>
 {spec.layers.map((id:string,i:number)=><div key={i} className="gs-plate-input">
 <select aria-label={'栅格 '+(i+1)} value={id} onChange={e=>{const layers=[...spec.layers],labels=[...spec.labels];layers[i]=e.target.value;labels[i]=year(layers[i]);update({layers,labels,versions:null})}}>
 {raster.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</select>
 <input aria-label={'标注 '+(i+1)} value={spec.labels[i]} onChange={e=>{const labels=[...spec.labels];labels[i]=e.target.value;update({labels})}}/>
 <button aria-label="移除时相" onClick={()=>update({layers:spec.layers.filter((_:any,j:number)=>i!==j),labels:spec.labels.filter((_:any,j:number)=>i!==j),versions:null},true)}>−</button></div>)}
 <button disabled={spec.layers.length>=9||raster.every(l=>spec.layers.includes(l.id))} onClick={()=>{const id=raster.find(l=>!spec.layers.includes(l.id))!.id;update({layers:[...spec.layers,id],labels:[...spec.labels,year(id)],versions:null},true)}}>＋ 添加时相</button>
 {zone('zones','分区边界')}{(spec.kind==='rank'||spec.companion==='rank')&&<label>名称字段<input value={spec.field} onChange={e=>update({field:e.target.value})}/></label>}
 {spec.kind==='locator'&&<>{zone('country','国家定位面')}{zone('province','省域定位面')}{['放大中心 X','放大中心 Y'].map((s,i)=><label key={i}>{s}<input type="range" min=".15" max=".85" step=".01" value={spec.zoom[i]} onChange={e=>{const zoom=[...spec.zoom];zoom[i]=+e.target.value;update({zoom})}}/></label>)}</>}
 </fieldset>
 <fieldset><legend>自由排版</legend><div className="gs-studio-row"><button aria-pressed={edit} onClick={()=>toggle(!edit)}>拖动元素</button>
 <button onClick={()=>update({},true)}>自动排版</button><button disabled={!history.current.length} onClick={()=>{set(history.current.pop());select('')}}>撤销</button></div>
 <label><input type="checkbox" checked={snap} onChange={e=>align(e.target.checked)}/> 边缘、中心和毫米吸附</label>
 {edit&&<><select value={focus} onChange={e=>select(e.target.value)}><option value="">选择元素</option>{opts(Object.fromEntries(Object.keys(boxes).map(k=>[k,label(k)])))}</select>
 {rect&&<div className="gs-studio-pair">{['左','上','宽','高'].map((v,i)=><label key={v}>{v} mm<input type="number" step=".5" value={spec.boxes[focus]?.[i]??rect[i]} onChange={e=>{const next:Rect=[...(spec.boxes[focus]||rect)] as Rect;next[i]=+e.target.value;place(focus,next)}}/></label>)}</div>}</>}
 <label>导入图版 JSON<input type="file" accept=".json" onChange={async e=>{
  const f=e.target.files?.[0];if(!f)return;
  try{
   if(f.size>1024*1024)throw Error('图版文件过大');
   const {recipe}=JSON.parse(await f.text());
   const remap=(id:string)=>{
    const found=project.layers.filter(l=>l.resource.version===recipe.versions[id]);
    const item=found.find(l=>l.id===id)||(found.length===1?found[0]:null);
    if(!item)throw Error('输入版本未能唯一匹配');return item.id
   };
   const v={...recipe,layers:recipe.layers.map(remap),versions:null};
   for(const name of ['zones','country','province'])if(v[name])v[name]=remap(v[name]);
   const result=await api('POST',url,{...v,dpi:120,fmt:'proof'});
   set({...result.recipe,labels:result.recipe.labels.length?result.recipe.labels:v.layers.map(year)});select('')
  }catch(e:any){fail(e.message)}
 }}/></label></fieldset>
 </div>
 <div className="gs-studio-canvas">
 <div className="gs-studio-row"><strong>{waiting?'正在核验…':error?'需调整':proof?spec.width+' × '+Number(proof.height.toFixed(2))+' mm · 预检通过':'选择工程栅格'}</strong>
 <select aria-label="输出分辨率" value={dpi} onChange={e=>quality(+e.target.value)}><option value={300}>300 DPI</option><option value={600}>600 DPI</option></select>
 {['pdf','svg','tiff','png','json'].map(f=><button key={f} disabled={!proof||waiting||saving||!!error} onClick={()=>download(f)}>{f.toUpperCase()}</button>)}</div>
 {exportError&&<p role="alert" className="gs-error">{exportError}</p>}
 {error&&<p className="gs-error" role="alert">{error} {proof?'· 保留上次预览':''}</p>}
 <div className="gs-studio-paper">{proof&&<div className="gs-plate-page" ref={canvas} style={{aspectRatio:proof.recipe.width+'/'+proof.height}}>
 <img alt="论文图版" src={'data:image/png;base64,'+proof.image}/>
 {edit&&moving&&snap&&<svg style={{position:'absolute',inset:0,width:'100%',height:'100%',pointerEvents:'none',zIndex:2}} viewBox={'0 0 '+proof.recipe.width+' '+proof.height}>
 {[0,.5,1].map(k=><path key={k} stroke="#ec5c32" strokeWidth=".22" strokeDasharray="1 1" d={'M'+(moving[0]+moving[2]*k)+' 0 V'+proof.height+' M0 '+(moving[1]+moving[3]*k)+' H'+proof.recipe.width}/>)}</svg>}
 {edit&&Object.entries(boxes).map(([id,box])=>{const [x,y,w,h]=id===focus&&moving?moving:box;return <button key={id} aria-label={label(id)} aria-pressed={focus===id}
 style={{left:x/proof.recipe.width*100+'%',top:y/proof.height*100+'%',width:w/proof.recipe.width*100+'%',height:h/proof.height*100+'%'}}
 onPointerDown={e=>start(e,id)} onPointerMove={translate} onPointerCancel={()=>{drag.current=null;move(undefined)}} onPointerUp={()=>{if(moving)place(id,moving);drag.current=null;move(undefined)}}>{label(id)}</button>})}
 </div>}</div>
 {proof&&<div className="gs-studio-note">{proof.caption.join(' · ')}<br/>{proof.methods}<br/>{proof.methods_en}</div>}
 </div></div>
}
