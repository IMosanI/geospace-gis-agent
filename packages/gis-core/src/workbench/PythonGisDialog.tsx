import {useDockedPanel} from './WorkspaceViews';
import React,{useEffect,useRef,useState} from 'react';
import {api,type Project,type Task,type Content} from './api';
import {useFloatingWindow} from './useFloatingWindow';
import {pythonExamples,pythonTaskLabel} from './pythonExamples.mjs';


export function PythonGisDialog({project,contents,tasks,initialTaskId,onChanged,onClose}:{project:Project;contents:Record<string,Content>;tasks:Task[];initialTaskId?:string;onChanged:()=>void|Promise<void>;onClose:()=>void}){
 const docked=useDockedPanel();
 const element=useRef<HTMLElement>(null),header=useFloatingWindow(element);
 const [environment,setEnvironment]=useState<any>(null),[code,setCode]=useState(pythonExamples.report),[kind,setKind]=useState('report');
 const [inputIds,setInputIds]=useState<string[]>([]),[name,setName]=useState('Python GIS成果'),[timeout,setTimeout]=useState(30);
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[reviewId,setReviewId]=useState(initialTaskId||''),[artifact,setArtifact]=useState<any>(null);
 const retry=useRef<{body:string;key:string}|null>(null);
 const jobs=tasks.filter(t=>t.request.tool_id==='python.run'),review=jobs.find(t=>t.id===reviewId);
 useEffect(()=>{if(initialTaskId)setReviewId(initialTaskId);},[initialTaskId]);
 const sources=project.layers.filter(layer=>contents[layer.id]&&contents[layer.id].kind!=='wms');
 useEffect(()=>{const abort=new AbortController();api('GET','/v1/projects/'+project.id+'/python/environment',undefined,abort.signal).then(setEnvironment).catch(e=>{if(!abort.signal.aborted)setError(e.message);});return()=>abort.abort();},[project.id]);
 useEffect(()=>{const abort=new AbortController();setArtifact(null);if(review?.artifact_id)api('GET','/v1/artifacts/'+review.artifact_id,undefined,abort.signal).then(setArtifact).catch(e=>{if(!abort.signal.aborted)setError(e.message);});return()=>abort.abort();},[review?.artifact_id]);
 function selectExample(value:string){setKind(value);setCode(pythonExamples[value]);setReviewId('');setError('');}
 async function confirm(task:Task){
  await api('POST','/v1/projects/'+project.id+'/tasks/'+task.id+'/confirm-python',{review_hash:task.execution.review_hash});
  await onChanged();
 }
 async function submit(event:React.FormEvent){
  event.preventDefault();if(busy)return;setBusy(true);setError('');
  try{
   const inputs=inputIds.map(id=>{const layer=project.layers.find(l=>l.id===id);if(!layer||!contents[id])throw new Error('输入图层已变化，请重新选择');return layer.resource;});
   const args={tool_id:'python.run',input:{code,inputs,output_kind:kind,timeout},output_name:name};
   const fingerprint=JSON.stringify(args);if(!retry.current||retry.current.body!==fingerprint)retry.current={body:fingerprint,key:crypto.randomUUID()};
   const task:Task=await api('POST','/v1/projects/'+project.id+'/tasks',{...args,request_key:retry.current.key});
   setReviewId(task.id);await confirm(task);retry.current=null;
  }catch(e:any){setError(e.message);await onChanged();}finally{setBusy(false);}
 }
 async function approve(){if(!review||busy)return;setBusy(true);setError('');try{await confirm(review);}catch(e:any){setError(e.message);}finally{setBusy(false);}}
 async function cancel(task:Task){try{await api('POST','/v1/projects/'+project.id+'/tasks/'+task.id+'/cancel');await onChanged();}catch(e:any){setError(e.message);}}
 const shownCode=review?review.request.input?.code:code;
 const logs=artifact?.metadata?.python;
 return <section className="gs-tool gs-python" ref={element} role={docked?'region':'dialog'} data-workspace-panel={docked||undefined} aria-label="Python GIS"><header {...header}><span>Python GIS</span>{!docked&&<button onClick={onClose} aria-label="关闭Python GIS">×</button>}</header>
  <p className="gs-description">使用GIS服务内的Python，无需另装环境。代码以当前用户权限在独立任务进程执行；仅运行你已查看并信任的代码。</p>
  <div className="gs-python-body"><aside><h3>环境</h3>{environment?<><p>Python {environment.python_version}</p><dl>{Object.entries(environment.packages).map(([name,value])=><React.Fragment key={name}><dt>{name}</dt><dd>{String(value||'未安装')}</dd></React.Fragment>)}</dl></>:<p>正在读取环境…</p>}
   <h3>脚本任务</h3><button onClick={()=>{setReviewId('');setError('');retry.current=null;}}>＋ 新脚本</button>{jobs.map(task=><div className={'gs-python-job '+(reviewId===task.id?'selected':'')} key={task.id}><button onClick={()=>{setReviewId(task.id);setError('');}}>{task.request.output_name||'Python脚本'}<small>{pythonTaskLabel(task)}</small></button>{['queued','running','cancelling'].includes(task.status)&&<button onClick={()=>cancel(task)} disabled={task.status==='cancelling'}>取消</button>}</div>)}
  </aside><div className="gs-python-editor">{review?<><div className="gs-python-summary"><strong>{review.request.output_name||'Python脚本'}</strong><span>{pythonTaskLabel(review)}</span><span>{review.request.input?.output_kind} · {review.request.input?.timeout}秒</span></div><p className="gs-muted">输入顺序：{review.request.input?.inputs?.map((ref:any,index:number)=>{const layer=project.layers.find(l=>l.resource.id===ref.id&&l.resource.version===ref.version);return index+': '+(layer?.name||'输入已变化');}).join('；')||'无'}</p></>:<div className="gs-python-parameters"><label>示例 / 输出<select aria-label="Python输出类型" value={kind} onChange={e=>selectExample(e.target.value)}><option value="report">文本与JSON报告</option><option value="vector">GeoJSON代表点</option><option value="raster">GeoTIFF波段标定</option></select></label><label>结果名称<input aria-label="Python结果名称" maxLength={200} value={name} onChange={e=>setName(e.target.value)}/></label><label>超时（秒）<input aria-label="Python超时" type="number" min="1" max="120" value={timeout} onChange={e=>setTimeout(Number(e.target.value))}/></label></div>}
   {!review&&<fieldset><legend>输入图层（勾选顺序对应inputs[0…]，最多8层）</legend>{sources.length?sources.map(layer=><label key={layer.id}><input type="checkbox" checked={inputIds.includes(layer.id)} disabled={!inputIds.includes(layer.id)&&inputIds.length>=8} onChange={e=>setInputIds(old=>e.target.checked?[...old,layer.id]:old.filter(id=>id!==layer.id))}/>{inputIds.includes(layer.id)?'['+inputIds.indexOf(layer.id)+'] ':''}{layer.name}</label>):<p className="gs-muted">尚无可用数据图层，可先运行无输入报告。</p>}</fieldset>}
   <label className="gs-python-code-label">{review?'待核对 / 历史代码':'代码'}<textarea aria-label="Python代码" readOnly={Boolean(review)} spellCheck={false} value={shownCode||''} onChange={e=>setCode(e.target.value)}/></label>
   <p className="gs-muted">inputs是临时文件路径数组；矢量使用EPSG:4326，栅格保留原CRS、网格与标定信息。将空间结果写入output_path；报告可赋值result（JSON类型），print输出会保留。每种输出示例可修改。</p>
   {review?.error&&<p className="gs-error" role="alert">{review.error}</p>}{logs&&<div className="gs-python-output"><h3>执行输出 · Python {logs.python_version}</h3><pre>{logs.stdout||'（无标准输出）'}{logs.stderr?'\n[stderr]\n'+logs.stderr:''}</pre>{artifact.type==='PythonReport'&&<pre>{JSON.stringify(artifact.result,null,2)}</pre>}{review?.output_layer_id&&<p>空间成果已加入当前工程，可在地图、属性表和其他工具中使用。</p>}</div>}
  </div></div>{error&&<p role="alert" className="gs-error">{error}</p>}
  <footer>{!docked&&<button onClick={onClose}>关闭</button>}{review?(review.status==='queued'&&!review.execution?.confirmed&&<button className="gs-primary" disabled={busy} onClick={approve}>{busy?'正在确认…':'已查看代码，确认执行'}</button>):<button className="gs-primary" disabled={busy||!code.trim()||!name.trim()||!Number.isInteger(timeout)||timeout<1||timeout>120} onClick={submit}>{busy?'正在提交…':'运行已查看的脚本'}</button>}</footer>
 </section>;
}
