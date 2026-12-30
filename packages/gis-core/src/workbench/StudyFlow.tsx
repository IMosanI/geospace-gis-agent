import React,{useEffect,useRef,useState} from 'react';
import {api,type Project} from './api.ts';

type Step={name:string;enabled:boolean;params:any};
type Props={project:Project;current:any;edit:(v:any)=>void;view:(v:any)=>void;blocked:boolean};
export function rebind(project:Project,params:any){
 const versions:Record<string,string>={};
 const resolve=(id:string)=>{
  const candidates=project.layers.filter(l=>l.resource.version===params.versions[id]);
  const match=candidates.find(l=>l.id===id)??(candidates.length===1?candidates[0]:undefined);
  if(!match)throw Error('输入版本无法唯一匹配，请核对当前工程');
  versions[match.id]=match.resource.version;
  return match.id;
 };
 if(!Array.isArray(params.layers)||params.layers.length!==2||!params.versions)throw Error('缺少输入或版本');
 return {...params,layers:params.layers.map(resolve),boundary:params.boundary?resolve(params.boundary):undefined,versions};
}
function saveFile(name:string,value:unknown){
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));
 a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
}
export function StudyFlow({project,current,edit,view,blocked}:Props){
 const key='geospace:study-flow:'+project.id;
 const [steps,set]=useState<Step[]>(()=>{try{const list=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(list)?list:[]}catch{return []}});
 const [results,show]=useState<Record<number,any>>({});
 const [error,fail]=useState('');
 const [loading,load]=useState(false);
 const [active,start]=useState(-1);
 const [open,expand]=useState(steps.length>0);
 const job=useRef<AbortController>();
 useEffect(()=>()=>job.current?.abort(),[]);
 function update(list:Step[]){
  if(list.length>32){fail('每个工作流最多 32 步');return}
  fail('');set(list);show({});expand(true);
  try{localStorage.setItem(key,JSON.stringify(list))}catch{fail('浏览器存储不足，请导出工作流')}
 }
 function patch(i:number,value:Partial<Step>){update(steps.map((s,k)=>k===i?{...s,...value}:s))}
 function move(i:number,offset:number){
  const next=steps.slice();next.splice(i+offset,0,...next.splice(i,1));update(next)
 }
 async function run(){
  const ctrl=new AbortController();job.current=ctrl;fail('');show({});
  let index=0;
  try{
   for(const [i,s] of steps.entries()){
    if(!s.enabled)continue;
    index=i;start(i);
    const params=rebind(project,s.params);
    const call=(action:string)=>api('POST','/v1/projects/'+project.id+'/spatial-study',{...params,action,include_project:false},ctrl.signal,600000);
    await call('inspect');
    if(ctrl.signal.aborted)break;
    const {images,...report}=await call('compare');
    if(ctrl.signal.aborted)break;
    show(old=>({...old,[i]:report}));
   }
  }catch(e:any){fail(ctrl.signal.aborted?'已停止等待和后续步骤':'第 '+(index+1)+' 步中止 · '+e.message)}
  finally{start(-1)}
 }
 const ready=current?.layers?.length===2;
 const label=(p:any)=>p.layers.map((id:string)=>project.layers.find(l=>l.id===id)?.name||'未匹配').join(' → ');
 return <section className="ga-flow" aria-label="比较工作流">
 <div className="ga-bar">
 <button aria-expanded={open} onClick={()=>expand(!open)}>比较工作流 · {steps.length} 步 {open?'⌃':'⌄'}</button>
 <button disabled={!ready||blocked||active>=0||loading} onClick={()=>update([...steps,{name:label(current),enabled:true,params:current}])}>加入当前方案</button>
 {active>=0&&<button onClick={()=>job.current?.abort()}>停止后续步骤</button>}
 </div>
 {open&&<>
 <small>先预检或比较，再加入方案。各步独立，按顺序执行，遇错停止。修改参数后重新预检，点击对应行的「替换」。</small>
 <fieldset disabled={loading||active>=0||blocked}>
 {steps.map((s,i)=>{
  const m=results[i]?.metrics;
  return <div key={i} className="ga-step">
   <div className="ga-bar"><input type="checkbox" aria-label={'启用步骤 '+(i+1)} checked={s.enabled} onChange={e=>patch(i,{enabled:e.target.checked})}/>
   <b>{i+1}</b><input aria-label={'步骤名称 '+(i+1)} maxLength={180} value={s.name} onChange={e=>patch(i,{name:e.target.value})}/>
   <button onClick={()=>edit(s.params)}>编辑</button><button disabled={!ready} onClick={()=>patch(i,{params:current})}>替换</button>
   <button disabled={!i} aria-label="上移" onClick={()=>move(i,-1)}>↑</button><button disabled={i===steps.length-1} aria-label="下移" onClick={()=>move(i,1)}>↓</button>
   <button onClick={()=>update(steps.filter((_,k)=>k!==i))}>删除</button></div>
   <small>{label(s.params)} · {s.params.resolution==='native'?'原始网格':'预览'} · {s.params.mode==='continuous'?'容差 '+s.params.tolerance:s.params.mode==='classes'?'分类转移':'矢量覆盖'} {active===i?' · 计算中…':''}</small>
   {m&&<div className="ga-bar"><strong>{m.valid.toLocaleString()} 个有效网格</strong>{m.mean_delta!=null?'平均变化 '+m.mean_delta.toFixed(6):'变化 '+m.changed_pct.toFixed(2)+'%'}<button onClick={()=>view(s.params)}>打开结果</button></div>}
  </div>
 })}
 <div className="ga-bar">
 <button className="ga-primary" disabled={!steps.some(s=>s.enabled)} onClick={run}>运行工作流</button>
 <button disabled={!steps.length} onClick={()=>saveFile('GeoSpace-workflow.json',{format:'geospace-study-1',steps,results})}>导出工作流</button>
 <label>载入并替换工作流<input type="file" aria-label="载入工作流" accept=".json,application/json" onChange={async e=>{
  const f=e.target.files?.[0];e.target.value='';if(!f)return;
  load(true);
  try{
   if(f.size>8*1024*1024)throw Error('文件过大');
   const data=JSON.parse(await f.text());
   if(data.format!=='geospace-study-1'||!Array.isArray(data.steps)||!data.steps.length||data.steps.length>32)throw Error('工作流格式无效');
   if(steps.length&&!window.confirm('替换当前比较工作流？'))return;
   const list:Step[]=[];
   for(const s of data.steps){
    const params=rebind(project,s.params);
    const {parameters,versions}=await api('POST','/v1/projects/'+project.id+'/spatial-study',{...params,action:'inspect',include_project:false});
    list.push({name:String(s.name).slice(0,180),enabled:s.enabled===true,params:{...parameters,versions}});
   }
   update(list)
  }catch(e:any){fail(e.message)}finally{load(false)}
 }}/></label></div></fieldset></>}
 {error&&<p role="alert">{error}</p>}
 </section>
}
