import {inputPorts,clearBinding} from './referencePorts.mjs';
import {stepStatus} from './runState.mjs';
import {useAdaptivePoll} from '../useAdaptivePoll';
import React,{useEffect,useRef,useState} from 'react';
import {api,download,toolName,toolDescription} from '../api';
import {useFloatingWindow} from '../useFloatingWindow';
import {ToolCatalogTree} from '../ToolCatalogTree';
import {createToolCatalog,filterToolCatalog} from '../toolCatalog.mjs';
import {PanelResize} from '../PanelResize';
import {resolveInput,initialScalarValue} from '../toolForm.mjs';
import {emptyGraph,addNode,connectNodes,removeNode,arrangeGraph,graphIssues,importGraph,displayGraph} from './graph.mjs';
import {ModelConfirmation} from './ModelConfirmation';
import {useGraphHistory} from "./useGraphHistory";
import {ModelCanvas} from './ModelCanvas';
import {ModelInspector} from './ModelInspector';
import {pythonModelScript} from './pythonExport.mjs';
const statusNames:any={pending:'待执行',queued:'排队',running:'执行中',cancelling:'正在取消',cancelled:'已取消',succeeded:'完成',failed:'失败',skipped:'已跳过'};
const snapshot=(graph:any)=>JSON.stringify(displayGraph(graph));
function fileDownload(text:string,name:string,type='application/json'){const blob=new Blob([text],{type}),url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=name.replace(/[\/:*?"<>|]/g,'_');link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
export function ModelBuilder({project,contents,onClose,onAccepted,onAuthorizeBrowserRun,onShowResult,onToggleAssistant,assistantOpen,embedded=false}:any){
 const floating=useRef<HTMLElement>(null),header=useFloatingWindow(floating),upload=useRef<HTMLInputElement>(null),alive=useRef(true),root='/v1/projects/'+project.id,key='geospace-model-draft-'+project.id;
 const {graph,setGraph,replaceGraph,undo,redo,canUndo,canRedo}=useGraphHistory(()=>{try{const value=sessionStorage.getItem(key);return value?displayGraph(importGraph(JSON.stringify(JSON.parse(value).graph))):emptyGraph();}catch{return emptyGraph();}});
 const [saved,setSaved]=useState<any>(()=>{try{return JSON.parse(sessionStorage.getItem(key)||'null')?.saved||null;}catch{return null;}});
 const draftEpoch=useRef(0);
 const [confirmation,setConfirmation]=useState<{message:string;action:()=>any}|null>(null);
 function requestAction(message:string,action:()=>any,confirm=true){
  if(confirm){setConfirmation({message,action});return;}
  void Promise.resolve().then(action).catch(e=>{if(alive.current)setError(e.message);});
 }
 function confirmAction(){const action=confirmation?.action;setConfirmation(null);if(action)requestAction('',action,false);}
 const [catalog,setCatalog]=useState<any[]>([]),[models,setModels]=useState<any[]>([]),[runs,setRuns]=useState<any[]>([]),[run,setRun]=useState<any>(null),[selected,setSelected]=useState<string|null>(null),[armed,setArmed]=useState<string|null>(null),[search,setSearch]=useState('');
 const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[error,setError]=useState(''),[serverIssues,setServerIssues]=useState<any[]>([]),[paletteWidth,setPaletteWidth]=useState(210),[inspectorWidth,setInspectorWidth]=useState(275),[maximized,setMaximized]=useState(false),[minimized,setMinimized]=useState(false),normalRect=useRef<any>(null);
 const [cloudScenes,setCloudScenes]=useState<any[]>([]);
 const [compact,setCompact]=useState(false),[paletteOpen,setPaletteOpen]=useState(false),[inspectorOpen,setInspectorOpen]=useState(false);
 useEffect(()=>{const e=floating.current;if(!e)return;const measure=()=>setCompact(e.clientWidth<850);measure();const observer=typeof ResizeObserver==='undefined'?null:new ResizeObserver(measure);observer?.observe(e);return()=>observer?.disconnect();},[]);
 const dirty=!saved||snapshot(saved.graph)!==snapshot(graph),latestGraph=useRef(graph);latestGraph.current=graph;
 const activeRun=run&&['queued','running','cancelling'].includes(run.status),sameRun=run&&snapshot(run.graph)===snapshot(graph);
 const layerKinds=Object.fromEntries(project.layers.map((l:any)=>[l.id,contents[l.id]?.kind]));
 const localIssues=graphIssues(graph,catalog,layerKinds),issues=[...localIssues,...serverIssues];
 useEffect(()=>{try{sessionStorage.setItem(key,JSON.stringify({graph,saved}));}catch{}setServerIssues([]);},[graph,saved,key]);
 useEffect(()=>{
  alive.current=true;const controller=new AbortController();
  api('GET',root+'/gee/scenes',undefined,controller.signal).then(v=>{if(alive.current)setCloudScenes(v.scenes);}).catch(()=>{});
  Promise.all([api('GET','/v1/model-tools',undefined,controller.signal),api('GET',root+'/models',undefined,controller.signal),api('GET',root+'/model-runs',undefined,controller.signal)]).then(([c,m,r])=>{if(!alive.current)return;setCatalog(c.tools.map((t:any)=>({...t,name:toolName(t),description:toolDescription(t)})));setModels(m.models);setRuns(r.runs);setRun(r.runs.find((v:any)=>['queued','running','cancelling'].includes(v.status))||null);}).catch(e=>{if(alive.current&&!controller.signal.aborted)setError(e.message);});
  return()=>{alive.current=false;controller.abort();};
 },[project.id]);
 const pollController=useRef<AbortController|null>(null),published=useRef(new Set<string>());
 useEffect(()=>{pollController.current=new AbortController();published.current.clear();return()=>pollController.current?.abort();},[project.id]);
 useAdaptivePoll(project.id+':models',async()=>{
  try{const m=await api('GET',root+'/models',undefined,pollController.current?.signal);if(alive.current)setModels(m.models);}catch{/* Keep existing models while disconnected. */}
 });
 useAdaptivePoll(project.id+':runs',async()=>{
  const signal=pollController.current?.signal;
  try{
   const r=await api('GET',root+'/model-runs',undefined,signal);if(!alive.current||signal?.aborted)return;
   setRuns(r.runs);setRun((old:any)=>old?r.runs.find((value:any)=>value.id===old.id)||old:r.runs.find((value:any)=>['queued','running','cancelling'].includes(value.status))||null);
   let changed=false;for(const value of r.runs)for(const output of value.outputs){const key=value.id+':'+output.node_id;if(!published.current.has(key)){published.current.add(key);changed=true;}}
   if(changed)onAccepted();
  }catch(e:any){if(alive.current&&!signal?.aborted)setError(e.message);}
 },Boolean(activeRun));
 const node=graph.nodes.find((n:any)=>n.id===selected);
 function edit(transform:(g:any)=>any){try{setGraph(transform(graph));setError('');}catch(e:any){setError(e.message);}}
 function connect(source:string,target:string,port:string){
  const from=graph.nodes.find((n:any)=>n.id===source),to=graph.nodes.find((n:any)=>n.id===target),expected=to?.kind==='output'?null:inputPorts(catalog.find((t:any)=>t.id===to?.tool_id),to).find((p:any)=>p.name===port)?.kind;
  const kind=from?.kind==='input'?contents[from.layer_id]?.kind:catalog.find((t:any)=>t.id===from?.tool_id)?.output_type;
  if(expected&&kind!==expected){setError('端口类型不匹配，请连接 '+(expected==='cloud'?'云场景':expected==='raster'?'栅格':'矢量')+' 数据');return;}
  try{const next=connectNodes(graph,source,target,port);next.nodes=next.nodes.map((n:any)=>{if(n.id!==target||n.kind!=='tool')return n;const params=clearBinding(n.parameters,port);return {...n,parameters:params};});setGraph(next);setArmed(null);setError('');}catch(e:any){setError(e.message);}
 }
 function add(kind:string,tool?:any){if(graph.nodes.length>=64){setError('首版模型最多 64 个节点');return;}const next=addNode(graph,kind,tool);const created=next.nodes.at(-1);created.position={x:60+(graph.nodes.length%3)*280,y:60+Math.floor(graph.nodes.length/3)*210};if(kind==='tool'){for(const [key,raw] of Object.entries(tool.input_schema.properties||{})){if(tool.ports.some((p:any)=>p.name===key))continue;const value=initialScalarValue(key,raw,resolveInput(tool.input_schema,raw),(tool.input_schema.required||[]).includes(key));if(value!==undefined&&!(tool.id.startsWith('insar.')&&['unit','quantity','positive_direction'].includes(key)))created.parameters[key]=value;}Object.assign(created.parameters,tool.catalog?.defaults);created.label=toolName(tool);}setGraph(next);setSelected(created.id);if(compact){setPaletteOpen(false);setInspectorOpen(true);}}
 function changeNode(value:any){setGraph((old:any)=>({...old,nodes:old.nodes.map((n:any)=>n.id===value.id?value:n)}));}
 function disconnect(target:string,port:string){setGraph((old:any)=>({...old,edges:old.edges.filter((e:any)=>e.target!==target||e.target_port!==port)}));}
 function keep(id:string){try{const next=addNode(graph,'output'),out=next.nodes.at(-1),source=graph.nodes.find((n:any)=>n.id===id);out.label=(source.label||'处理')+'成果';out.position={x:Math.min(20000,source.position.x+280),y:source.position.y};setGraph(connectNodes(next,id,out.id,'source'));setSelected(out.id);}catch(e:any){setError(e.message);}}
 async function save(){const current=graph,epoch=draftEpoch.current;setBusy(true);setError('');try{const value=await api(saved?'PATCH':'POST',root+'/models'+(saved?'/'+saved.id:''),{graph:current,...(saved?{revision:saved.revision}:{})});if(alive.current&&epoch===draftEpoch.current){setSaved(value);if(latestGraph.current===current)replaceGraph(value.graph);setModels((old:any[])=>[value,...old.filter(m=>m.id!==value.id)]);setMessage('模型已保存 · 修订 '+value.revision);}return value;}catch(e:any){if(alive.current)setError(e.message);return null;}finally{if(alive.current)setBusy(false);}}
 async function validate(){setBusy(true);setError('');const current=graph;try{const result=await api('POST',root+'/models/validate',current);if(alive.current&&latestGraph.current===current){setServerIssues(result.issues);setMessage(result.valid?'检查通过，可以运行':'检查未通过，请修正下面的问题');if(result.issues[0]?.node_id)setSelected(result.issues[0].node_id);}return result.valid;}catch(e:any){if(alive.current)setError(e.message);return false;}finally{if(alive.current)setBusy(false);}}
 const retry=useRef<any>(null);
 async function start(){if(!saved||dirty)return;const current=graph;setBusy(true);setError('');try{const check=await api('POST',root+'/models/validate',current);if(!alive.current)return;if(latestGraph.current!==current){setMessage('模型已修改，请保存后重新运行');return;}if(!check.valid){setServerIssues(check.issues);setMessage('参数检查未通过，请修正标出的节点');if(check.issues[0]?.node_id)setSelected(check.issues[0].node_id);return;}const fingerprint=saved.id+':'+saved.revision;if(retry.current?.fingerprint!==fingerprint)retry.current={fingerprint,key:crypto.randomUUID()};const r=await api('POST',root+'/model-runs',{model_id:saved.id,revision:saved.revision,request_key:retry.current.key});if(alive.current){setRun(r);setMessage('模型已提交，按节点配置执行；浏览器节点需工作台确认');onAuthorizeBrowserRun?.(r.id);retry.current=null;}}catch(e:any){if(alive.current)setError(e.message);}finally{if(alive.current)setBusy(false);}}
 async function cancel(){if(!run)return;setBusy(true);try{const result=await api('POST',root+'/model-runs/'+run.id+'/cancel');if(alive.current)setRun(result);}catch(e:any){if(alive.current)setError(e.message);}finally{if(alive.current)setBusy(false);}}
 function load(model:any){requestAction('当前模型有未保存的修改。继续载入会替换画板，是否继续？',()=>{draftEpoch.current++;replaceGraph(displayGraph(model.graph),true);setSaved(model);setSelected(null);setArmed(null);setMessage('已载入 '+model.graph.name);setError('');retry.current=null;},dirty&&graph.nodes.length>0);}
 function newModel(){requestAction('当前模型尚未保存。是否开始新模型？',()=>{draftEpoch.current++;replaceGraph(emptyGraph(),true);setSaved(null);setSelected(null);setArmed(null);setMessage('');setError('');},dirty&&graph.nodes.length>0);}
 async function importFile(file:File){if(file.size>256*1024){setError('模型文件不能超过 256 KiB');return;}try{const parsed=importGraph(await file.text());if(!alive.current)return;requestAction('导入模型会替换未保存的画板，是否继续？',()=>{parsed.nodes=parsed.nodes.map((n:any)=>{if(n.kind==='input')return {...n,layer_id:null};if(n.kind!=='tool')return n;const t=catalog.find((t:any)=>t.id===n.tool_id),parameters={...n.parameters};for(const p of t?.ports||[])delete parameters[p.name];for(const slot of t?.reference_lists||[])if(Array.isArray(parameters[slot]))parameters[slot]=parameters[slot].map((row:any)=>{const next={...row};for(const key of ['id','kind','version','node_id'])delete next[key];return next;});delete parameters.dataset_id;return {...n,parameters};});draftEpoch.current++;replaceGraph(parsed,true);setSaved(null);setSelected(null);setMessage('导入成功。请重新选择本工程的输入图层，防止使用其他工程的数据。');setError('');},dirty&&graph.nodes.length>0);}catch(e:any){setError(e.message);}}
 function maximize(){const e=floating.current;if(!e)return;if(maximized){Object.assign(e.style,normalRect.current);setMaximized(false);}else{normalRect.current={left:e.style.left,top:e.style.top,width:e.style.width,height:e.style.height};Object.assign(e.style,{left:'0px',top:'0px',width:'100%',height:'100%'});setMaximized(true);setMinimized(false);}}
 function close(){requestAction('模型尚未保存。关闭后本次草稿仍保留在当前浏览器窗口，是否关闭？',onClose,dirty&&graph.nodes.length>0);}
 function historyAction(forward:boolean){
  if(busy)return;
  if(forward)redo();else undo();
  setArmed(null);setError("");
 }
 const statuses=sameRun?Object.fromEntries(run.steps.map((s:any)=>[s.id,stepStatus(s)])):{};
 return <section ref={floating} className={'gs-model-builder'+(minimized?' minimized':'')+(compact?' compact':'')} data-workspace-panel={embedded||undefined} role={embedded?'region':'dialog'} aria-label="地理处理模型构建器" onKeyDown={event=>{
  if(!(event.ctrlKey||event.metaKey)||event.defaultPrevented||(event.target as HTMLElement).closest?.("input,textarea,select,[contenteditable=true]"))return;
  const key=event.key.toLowerCase();
  if(key==="z"||key==="y"){
   event.preventDefault();
   historyAction(key==="y"||event.shiftKey);
  }
 }} style={minimized?{height:52}:undefined}>
  <header {...(embedded?{}:header)}><h2>模型构建器</h2><span>{dirty?'未保存':'已保存'} · {graph.nodes.length} 节点</span>{onToggleAssistant&&<button className="gs-model-assistant" aria-pressed={assistantOpen} onClick={onToggleAssistant}>GIS 助手</button>}{!embedded&&<div className="gs-model-title-actions"><button aria-label={minimized?'恢复模型窗口':'最小化模型窗口'} onClick={()=>setMinimized(!minimized)}>{minimized?'□':'−'}</button><button aria-label={maximized?'还原模型窗口':'最大化模型窗口'} onClick={maximize}>{maximized?'▣':'□'}</button><button aria-label="关闭模型构建器" onClick={close}>×</button></div>}</header>
  {!minimized&&<><div className="gs-model-toolbar">{compact&&<><button aria-expanded={paletteOpen} onClick={()=>{setPaletteOpen(!paletteOpen);setInspectorOpen(false);}}>工具库</button><button aria-expanded={inspectorOpen} onClick={()=>{setInspectorOpen(!inspectorOpen);setPaletteOpen(false);}}>参数</button></>}<input aria-label="模型名称" value={graph.name} maxLength={200} onChange={e=>setGraph((g:any)=>({...g,name:e.target.value}))}/><button onClick={newModel} disabled={busy}>新建</button><button onClick={()=>void save()} disabled={busy||!graph.name.trim()}>保存</button><button onClick={()=>edit(arrangeGraph)}>自动排列</button><button aria-label="撤销模型修改" disabled={busy||!canUndo} onClick={()=>historyAction(false)}>↶</button><button aria-label="重做模型修改" disabled={busy||!canRedo} onClick={()=>historyAction(true)}>↷</button><button onClick={()=>upload.current?.click()} disabled={busy}>导入</button><button onClick={()=>fileDownload(JSON.stringify(graph,null,2),graph.name+'.geospace.model.json')}>导出</button><button onClick={()=>fileDownload(pythonModelScript(graph,project.id),graph.name+'.py','text/x-python')}>Python 脚本</button><button onClick={()=>void validate()} disabled={busy||!catalog.length}>检查</button><button className="gs-primary" onClick={()=>void start()} disabled={busy||dirty||!!activeRun||!catalog.length||!!localIssues.length} title={dirty?'先保存当前模型，再运行':localIssues.length?'先修正画板问题':'运行保存的模型'}>{busy?'处理中…':'▶ 运行'}</button><button onClick={()=>void cancel()} disabled={busy||!activeRun}>取消</button></div>
  <div className="gs-model-saved"><label>保存的模型<select aria-label="载入保存的模型" value={saved?.id||''} onChange={e=>{const m=models.find(m=>m.id===e.target.value);if(m)load(m);}}><option value="">选择模型…</option>{models.map(m=><option key={m.id} value={m.id}>{m.graph.name} · r{m.revision}</option>)}</select></label>{saved&&<button disabled={busy} onClick={()=>requestAction('删除工程中保存的模型？运行记录和当前画板会保留。',async()=>{try{await api('DELETE',root+'/models/'+saved.id+'?revision='+saved.revision);setModels(old=>old.filter(m=>m.id!==saved.id));draftEpoch.current++;setSaved(null);}catch(e:any){setError(e.message);}})}>删除保存副本</button>}<small>右侧端口 → 下一步输入 · 选中连线后按 Delete 删除 · 保存后运行</small></div>
  <div className="gs-model-body"><aside className="gs-model-palette" style={{width:paletteWidth,display:!compact||paletteOpen?undefined:'none'}}><h3>工具与数据</h3><div className="gs-model-add"><button onClick={()=>add('input')}>＋ 输入</button><button onClick={()=>add('output')}>＋ 输出</button></div><input aria-label="搜索模型工具" placeholder="搜索工具…" value={search} onChange={e=>setSearch(e.target.value)}/>{!catalog.length&&<p>正在读取工具协议…</p>}<ToolCatalogTree compact entries={filterToolCatalog(createToolCatalog(catalog,{splitQueries:false}),search)} searching={Boolean(search.trim())} onRun={tool=>add('tool',tool)}/><p className="gs-model-palette-note">{catalog.length} 个已注册工具。QGIS 通用算法和数据库查询目前使用各自的工具窗口。</p></aside>
  {!compact&&<PanelResize axis="horizontal" label="调整模型工具库宽度" value={paletteWidth} min={160} max={350} onChange={setPaletteWidth}/>}
  <ModelCanvas graph={graph} catalog={catalog} layers={project.layers} layerKinds={layerKinds} selected={selected} armed={armed} statuses={statuses} onSelect={(id:string|null)=>{setSelected(id);if(compact&&id){setInspectorOpen(true);setPaletteOpen(false);}}} onArm={setArmed} onConnect={connect} onError={setError} onMove={(id:string,position:any)=>setGraph((g:any)=>({...g,nodes:g.nodes.map((n:any)=>n.id===id?{...n,position}:n)}))} onRemoveEdge={(id:string)=>setGraph((g:any)=>({...g,edges:g.edges.filter((e:any)=>e.id!==id)}))}/>
  {!compact&&<PanelResize axis="horizontal" label="调整模型参数栏宽度" value={inspectorWidth} min={210} max={420} direction={-1} onChange={setInspectorWidth}/>}
  <aside className="gs-model-inspector" style={{width:inspectorWidth,display:!compact||inspectorOpen?undefined:'none'}}><ModelInspector key={selected||'empty'} node={node} graph={graph} catalog={catalog} project={{...project,earthengine_scenes:cloudScenes}} contents={contents} issues={issues} onChange={changeNode} onConnect={connect} onDisconnect={disconnect} onDelete={(id:string)=>{edit(g=>removeNode(g,id));setSelected(null);}} onKeep={keep}/></aside></div>
  <footer className="gs-model-log"><div className="gs-model-log-heading"><strong>{run?run.graph.name+' · '+statusNames[run.status]:'检查与执行记录'}</strong><select aria-label="选择模型执行记录" value={run?.id||''} onChange={e=>setRun(runs.find(r=>r.id===e.target.value)||null)}><option value="">选择执行记录…</option>{runs.map(r=><option value={r.id} key={r.id}>{r.graph.name} · {statusNames[r.status]} · {new Date(r.created_at).toLocaleTimeString()}</option>)}</select></div>
   <div className="gs-model-log-content" aria-live="polite">{error&&<p role="alert" className="gs-model-error">{error}</p>}{message&&<p>{message}</p>}{run?.error&&<p role="alert" className="gs-model-error">{run.error}</p>}{issues.slice(0,12).map((i:any,index:number)=><button key={index} className="gs-model-issue" onClick={()=>i.node_id&&setSelected(i.node_id)}>{i.node_id?graph.nodes.find((n:any)=>n.id===i.node_id)?.label+'：':''}{i.message}</button>)}{run&&<div className="gs-model-step-log">{run.steps.map((s:any)=><span key={s.id}>{run.graph.nodes.find((n:any)=>n.id===s.id)?.label||s.id} · {stepStatus(s)}</span>)}</div>}{run?.outputs.map((o:any)=><div className="gs-model-output-result" key={o.node_id}><span>✓ {o.name} · {o.layer_id?'已加入地图':'文件成果'}</span>{o.layer_id&&onShowResult&&<button onClick={()=>onShowResult(o.layer_id)}>查看结果</button>}{o.artifact_id&&<button onClick={()=>download('/v1/artifacts/'+o.artifact_id,o.name+'.json').catch((e:any)=>setError(e.message))}>下载成果</button>}</div>)}{!run&&!issues.length&&!message&&<p>模型由 GIS 服务协调，工具按节点选择的执行位置计算。先保存，再检查和运行。</p>}</div>
  </footer></>}
  {confirmation&&<ModelConfirmation message={confirmation.message} onConfirm={confirmAction} onCancel={()=>setConfirmation(null)}/>}
  <input ref={upload} type="file" accept=".json" hidden onChange={e=>{const f=e.target.files?.[0];if(f)void importFile(f);e.target.value='';}}/>
 </section>;
}
