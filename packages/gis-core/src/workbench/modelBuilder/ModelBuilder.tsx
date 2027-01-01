import {ProcessingLibrary,useProcessing} from './Processing';
import {studyGraph,processingInput,outputKind} from './processing.mjs';
import {algorithmNames} from '../QgisCatalog';
import {bindingsUpdated, inputBaseline, reviewInputs, type Review} from './inputReview.ts';
import {EngineReview, EngineReceipt} from './ModelEngineReview';
import {inputPorts,clearBinding,toolParameterFields,paramTypeCompatible,PARAM_TYPE_LABELS,DATA_KIND_LABELS} from './referencePorts.mjs';
import {stepStatus} from './runState.mjs';
import {useAdaptivePoll} from '../useAdaptivePoll';
import React,{useEffect,useMemo,useRef,useState} from 'react';
import {api,download,toolName,toolDescription} from '../api';
import {useFloatingWindow} from '../useFloatingWindow';
import {ToolCatalogTree} from '../ToolCatalogTree';
import {createToolCatalog,filterToolCatalog} from '../toolCatalog.mjs';
import {PanelResize} from '../PanelResize';
import {WorkbenchMenu} from '../WorkbenchMenu';
import {resolveInput,initialScalarValue} from '../toolForm.mjs';
import {
  emptyGraph,
  addNode,
  connectNodes,
  removeNode,
  removeNodes,
  duplicateNodes,
  extractParamNode,
  addGroup,
  updateGroup,
  removeGroup,
  wrapNodesInGroup,
  addNote,
  updateNote,
  removeNote,
  arrangeGraph,
  graphIssues,
  importGraph,
  displayGraph,
} from './graph.mjs';
import {MaskVerification} from './MaskVerification';
import {ModelConfirmation} from './ModelConfirmation';
import {useGraphHistory} from './useGraphHistory';
import {ModelCanvas} from './ModelCanvas';
import {ModelInspector} from './ModelInspector';
import {pythonModelScript} from './pythonExport.mjs';

import {findOpenPosition} from './nodeLayout.mjs';

const statusNames:any={pending:'待执行',queued:'排队',running:'执行中',cancelling:'正在取消',cancelled:'已取消',succeeded:'完成',failed:'失败',skipped:'已跳过'};
function canonical(value:any):any{
  if(Array.isArray(value))return value.map(canonical);
  if(value&&typeof value==='object'){
    const out:any={};
    for(const key of Object.keys(value).sort())out[key]=canonical(value[key]);
    return out;
  }
  return value;
}
const snapshot=(graph:any)=>JSON.stringify(canonical(displayGraph(graph)));

function fileDownload(text:string,name:string,type='application/json'){
  const blob=new Blob([text],{type}),url=URL.createObjectURL(blob),link=document.createElement('a');
  link.href=url;link.download=name.replace(/[\/:*?"<>|]/g,'_');link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function fileDownloadBase64(base64:string,name:string,type='application/zip'){
  const bytes=Uint8Array.from(atob(base64),c=>c.charCodeAt(0));
  const blob=new Blob([bytes],{type}),url=URL.createObjectURL(blob),link=document.createElement('a');
  link.href=url;link.download=name.replace(/[\/:*?"<>|]/g,'_');link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}

async function readFileBase64(file:File):Promise<string>{
  const buf=typeof file.arrayBuffer==='function'?await file.arrayBuffer():await new Promise<ArrayBuffer>((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result as ArrayBuffer);
    reader.onerror=()=>reject(reader.error||new Error('读取文件失败'));
    reader.readAsArrayBuffer(file);
  });
  const bytes=new Uint8Array(buf);
  let binary='';
  for(let i=0;i<bytes.length;i+=0x8000){
    binary+=String.fromCharCode.apply(null,Array.from(bytes.subarray(i,i+0x8000)) as number[]);
  }
  return btoa(binary);
}

function initToolNodeDefaults(node:any,tool:any){
  if(tool.id==='qgis.run'){
    const id=tool.processing;
    node.implementation_id='qgis';
    node.parameters=processingInput(id,tool.contracts[id]);
    node.label=algorithmNames[id]||id;
    return;
  }
  for(const [key,raw] of Object.entries(tool.input_schema.properties||{})){
    if((tool.ports||[]).some((p:any)=>p.name===key))continue;
    const value=initialScalarValue(key,raw,resolveInput(tool.input_schema,raw),(tool.input_schema.required||[]).includes(key));
    if(value!==undefined&&!(tool.id.startsWith('insar.')&&['unit','quantity','positive_direction'].includes(key)))node.parameters[key]=value;
  }
  Object.assign(node.parameters,tool.catalog?.defaults);
  node.label=toolName(tool);
}

export function ModelBuilder({project,contents,onClose,onAccepted,onAuthorizeBrowserRun,onShowResult,onToggleAssistant,assistantOpen,headerActions,embedded=false}:any){
  const floating=useRef<HTMLElement>(null),header=useFloatingWindow(floating),upload=useRef<HTMLInputElement>(null),alive=useRef(true),viewportRef=useRef<any>(null);
  const root='/v1/projects/'+project.id,key='geospace-model-draft-'+project.id;
  const {graph,setGraph,replaceGraph,undo,redo,canUndo,canRedo}=useGraphHistory(()=>{try{const value=sessionStorage.getItem(key);return value?displayGraph(importGraph(JSON.stringify(JSON.parse(value).graph))):emptyGraph();}catch{return emptyGraph();}});
  const [saved,setSaved]=useState<any>(()=>{try{return JSON.parse(sessionStorage.getItem(key)||'null')?.saved||null;}catch{return null;}});
  const draftEpoch=useRef(0);
  const [confirmation,setConfirmation]=useState<{message:string;title?:string;confirmLabel?:string;action:()=>any}|null>(null);
  function requestAction(message:string,action:()=>any,confirm=true){
    if(confirm){setConfirmation({message,action});return;}
    void Promise.resolve().then(action).catch(e=>{if(alive.current)setError(e.message);});
  }
  function confirmAction(){const action=confirmation?.action;setConfirmation(null);if(action)requestAction('',action,false);}

  const [catalog,setCatalog]=useState<any[]>([]),[models,setModels]=useState<any[]>([]),[runs,setRuns]=useState<any[]>([]),[run,setRun]=useState<any>(null);
  const [selectedIds,setSelectedIds]=useState<string[]>([]),[armed,setArmed]=useState<string|null>(null),[search,setSearch]=useState('');
  const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[error,setError]=useState(''),[serverIssues,setServerIssues]=useState<any[]>([]);
  const [paletteWidth,setPaletteWidth]=useState(224),[inspectorWidth,setInspectorWidth]=useState(286),[maximized,setMaximized]=useState(false),[minimized,setMinimized]=useState(false),normalRect=useRef<any>(null);
  const [cloudScenes,setCloudScenes]=useState<any[]>([]);
  const [compact,setCompact]=useState(false);
  const [paletteOpen,setPaletteOpen]=useState(true);
  const [inspectorOpen,setInspectorOpen]=useState(false);
  const [logExpanded,setLogExpanded]=useState(false);
  const [reviewed,setReviewed]=useState<Review|null>(null);
  const [importWarnings,setImportWarnings]=useState<string[]>([]);
  const [toolboxImport,setToolboxImport]=useState<{filename:string;content_base64:string;models:Array<{id:string;name:string;display_name:string}>;selected:string}|null>(null);

  const selected=selectedIds[0]||null;
  const setSelected=(id:string|null)=>setSelectedIds(id?[id]:[]);

  useEffect(()=>{
    const e=floating.current;if(!e)return;
    const measure=()=>{
      const nextCompact=e.clientWidth<640;
      setCompact(prev=>{
        if(prev!==nextCompact&&nextCompact){setPaletteOpen(false);setInspectorOpen(false);}
        return nextCompact;
      });
    };
    measure();
    const observer=typeof ResizeObserver==='undefined'?null:new ResizeObserver(measure);
    observer?.observe(e);
    return()=>observer?.disconnect();
  },[]);

  const dirty=!saved||snapshot(saved.graph)!==snapshot(graph),latestGraph=useRef(graph);latestGraph.current=graph;
  const lastReview=reviewed&&reviewed.epoch===draftEpoch.current&&reviewed.project===project.id?reviewed:null;
  const graphReview=lastReview&&!serverIssues.length&&!error&&lastReview.key===snapshot(graph)?lastReview:null;
  const inputsUpdated=graphReview&&bindingsUpdated(graphReview,project);
  const currentReview=inputsUpdated?null:graphReview;
  const projectId=useRef(project.id);projectId.current=project.id;
  const activeRun=run&&['queued','running','cancelling'].includes(run.status),sameRun=run&&snapshot(run.graph)===snapshot(graph);
  const layerKinds=useMemo(()=>Object.fromEntries(project.layers.map((l:any)=>[l.id,contents[l.id]?.kind])),[project.layers,contents]);
  const processing=useProcessing(graph,catalog,setCatalog);
  function template(single:boolean){
    requestAction('载入研究模板将替换当前画板，是否继续？',()=>{
      draftEpoch.current++;
      const next=studyGraph(project.layers,single?['delta']:undefined);
      replaceGraph(displayGraph(next,catalog),true);
      setSaved(null);setSelected(null);setArmed(null);setError('');setImportWarnings([]);setToolboxImport(null);
      setMessage('已按唯一图层名匹配。请核对县界与波段，赣州矢量计算使用 EPSG:32650。');
    },dirty&&graph.nodes.length>0);
  }
  const localIssues=useMemo(()=>graphIssues(graph,catalog,layerKinds),[graph,catalog,layerKinds]);
  const issues=useMemo(()=>[...localIssues,...serverIssues],[localIssues,serverIssues]);
  const usableLayers=useMemo(()=>project.layers.filter((l:any)=>['vector','raster'].includes(contents[l.id]?.kind)),[project.layers,contents]);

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
      let changed=false;for(const value of r.runs)for(const output of value.outputs){const k=value.id+':'+output.node_id;if(!published.current.has(k)){published.current.add(k);changed=true;}}
      if(changed)onAccepted();
    }catch(e:any){if(alive.current&&!signal?.aborted)setError(e.message);}
  },Boolean(activeRun));

  const node=graph.nodes.find((n:any)=>n.id===selected);
  function edit(transform:(g:any)=>any,options?:{coalesce?:string}){try{setGraph(transform(graph),options);setError('');}catch(e:any){setError(e.message);}}

  function connectInGraph(currentGraph:any,source:string,target:string,port:string){
    const from=currentGraph.nodes.find((n:any)=>n.id===source),to=currentGraph.nodes.find((n:any)=>n.id===target);
    if(!from||!to)throw new Error('连接节点不存在');
    if(from.kind==='param'){
      if(to.kind!=='tool')throw new Error('共享参数只能连接到处理工具的参数端口');
      const targetTool=catalog.find((t:any)=>t.id===to.tool_id);
      const field=toolParameterFields(targetTool).find((f:any)=>f.key===port&&f.paramKind);
      if(!field)throw new Error('该端口不支持共享参数连接');
      if(!paramTypeCompatible(from.value_type,field.paramKind)){
        throw new Error('参数类型不匹配，需要 '+(PARAM_TYPE_LABELS[field.paramKind]||field.paramKind)+' 参数');
      }
      const next=connectNodes(currentGraph,source,target,port);
      next.nodes=next.nodes.map((n:any)=>n.id===target?{...n,parameters:clearBinding(n.parameters,port)}:n);
      return next;
    }
    const expected=to?.kind==='output'?null:inputPorts(catalog.find((t:any)=>t.id===to?.tool_id),to).find((p:any)=>p.name===port)?.kind;
    const kind=from?.kind==='input'?contents[from.layer_id]?.kind:outputKind(catalog.find((t:any)=>t.id===from?.tool_id),from);
    if(expected&&kind!==expected){
      throw new Error('端口类型不匹配，请连接 '+(DATA_KIND_LABELS[expected]||expected)+' 数据');
    }
    const next=connectNodes(currentGraph,source,target,port);
    next.nodes=next.nodes.map((n:any)=>{
      if(n.id!==target||n.kind!=='tool')return n;
      return {...n,parameters:clearBinding(n.parameters,port)};
    });
    return next;
  }

  function connect(source:string,target:string,port:string){
    try{
      setGraph((old:any)=>connectInGraph(old,source,target,port));
      setArmed(null);setError('');
    }catch(e:any){setError(e.message);}
  }

  function nextPlacement(boxSize?:{width:number;height:number},avoidGroups=false){
    const preferred=viewportRef.current?.centerPoint?.()||{x:60,y:60};
    return findOpenPosition(graph,preferred,boxSize,catalog,{avoidGroups});
  }

  function add(kind:string,toolOrOptions?:any){
    if(kind==='group'){
      if(selectedIds.length){edit(g=>wrapNodesInGroup(g,selectedIds,catalog));return;}
      edit(g=>addGroup(g,{position:toolOrOptions?.position||nextPlacement({width:440,height:300},true)}));
      return;
    }
    if(kind==='note'){edit(g=>addNote(g,{position:toolOrOptions?.position||nextPlacement({width:250,height:150},true)}));return;}
    if(graph.nodes.length>=64){setError('模型最多 64 个节点');return;}
    const boxSize=kind==='input'?{width:264,height:124}:kind==='param'?{width:256,height:122}:kind==='output'?{width:264,height:126}:{width:286,height:210};
    const position=toolOrOptions?.position||nextPlacement(boxSize);
    const next=addNode(graph,kind,{...toolOrOptions,position});
    const created=next.nodes.at(-1);
    if(kind==='tool'&&toolOrOptions)initToolNodeDefaults(created,toolOrOptions);
    setGraph(next);
    setSelected(created.id);
    if(created.tool_id==="qgis.run")setInspectorOpen(true);
  }

  function branch(node:any,output:string){
    const incoming=graph.edges.filter((e:any)=>e.target===node.id);
    if(graph.nodes.length>=64||incoming.length+graph.edges.length>128){setError('分支超出模型容量');return;}
    const copy=structuredClone(node);
    copy.id=crypto.randomUUID();copy.label=(node.label+' · '+output).slice(0,200);
    copy.parameters.output_parameter=output;
    copy.position=nextPlacement({width:286,height:220});
    const edges=incoming.map((e:any)=>({...e,id:crypto.randomUUID(),target:copy.id}));
    setGraph({...graph,nodes:[...graph.nodes,copy],edges:[...graph.edges,...edges]});
    setSelected(copy.id);
  }

  function spawnFromMenu(payload:any){
    try{
      if(payload.kind==='group'){setGraph((old:any)=>addGroup(old,{position:payload.position}));setError('');return;}
      if(payload.kind==='note'){setGraph((old:any)=>addNote(old,{position:payload.position}));setError('');return;}
      if(graph.nodes.length>=64){setError('模型最多 64 个节点');return;}
      let next=addNode(graph,payload.kind,payload.kind==='tool'?{...payload.tool,position:payload.position}:payload);
      const created=next.nodes.at(-1);
      if(payload.kind==='tool'&&payload.tool)initToolNodeDefaults(created,payload.tool);
      if(payload.autoConnect){
        const {source,target,targetPort}=payload.autoConnect;
        if(source)next=connectInGraph(next,source,created.id,targetPort);
        else if(target)next=connectInGraph(next,created.id,target,targetPort);
      }
      setGraph(next);
      setSelected(created.id);
      if(created.tool_id==="qgis.run")setInspectorOpen(true);
      setArmed(null);setError('');
    }catch(e:any){setError(e.message);}
  }

  function spawnInputForPort(toolNodeId:string,port:any){
    try{
      const target=graph.nodes.find((n:any)=>n.id===toolNodeId);
      if(!target)return;
      const defaultLayer=usableLayers.find((l:any)=>contents[l.id]?.kind===port.kind);
      const position={x:Math.max(24,target.position.x-310),y:target.position.y};
      let next=addNode(graph,'input',{layer_id:defaultLayer?.id,label:defaultLayer?.name||'输入图层',position});
      const created=next.nodes.at(-1);
      if(defaultLayer)next=connectInGraph(next,created.id,toolNodeId,port.name);
      else next=connectNodes(next,created.id,toolNodeId,port.name);
      setGraph(next);
      setSelected(created.id);
      setError('');
    }catch(e:any){setError(e.message);}
  }

  function handleExtractParam(toolNodeId:string,field:any){
    try{
      const toolNode=graph.nodes.find((n:any)=>n.id===toolNodeId);
      const {graph:next,node:created}=extractParamNode(graph,toolNodeId,field,toolNode?.parameters?.[field.key],undefined,catalog);
      setGraph(next);
      setSelected(created.id);
      setError('');
    }catch(e:any){setError(e.message);}
  }

  function changeNode(value:any,options?:{coalesce?:string}){
    setGraph((old:any)=>({...old,nodes:old.nodes.map((n:any)=>n.id===value.id?value:n)}),options);
  }

  function moveNodes(updates:Record<string,{x:number;y:number}>){
    setGraph((old:any)=>({...old,nodes:old.nodes.map((n:any)=>updates[n.id]?{...n,position:updates[n.id]}:n)}));
  }

  function disconnect(target:string,port:string){
    setGraph((old:any)=>({...old,edges:old.edges.filter((e:any)=>e.target!==target||e.target_port!==port)}));
  }

  function deleteNodes(ids:string[]){
    edit(g=>removeNodes(g,ids));
    setSelectedIds(old=>old.filter(id=>!ids.includes(id)));
  }

  function handleDuplicateNodes(ids:string[]){
    try{
      const {graph:next,createdIds}=duplicateNodes(graph,ids);
      setGraph(next);
      setSelectedIds(createdIds);
      setError('');
    }catch(e:any){setError(e.message);}
  }

  function handleSelect(id:string|null,options?:{multi?:boolean}){
    if(!id){setSelectedIds([]);return;}
    if(options?.multi){
      setSelectedIds(old=>old.includes(id)?old.filter(item=>item!==id):[id,...old]);
    }else{
      setSelectedIds([id]);
    }
  }

  function keep(id:string){
    try{
      const next=addNode(graph,'output'),out=next.nodes.at(-1),source=graph.nodes.find((n:any)=>n.id===id);
      out.label=(source.label||'处理')+'成果';
      out.position={x:Math.min(20000,source.position.x+340),y:source.position.y};
      setGraph(connectNodes(next,id,out.id,'source'));
      setSelected(out.id);
    }catch(e:any){setError(e.message);}
  }

  async function save(){
    const current=graph,epoch=draftEpoch.current;setBusy(true);setError('');
    try{
      const value=await api(saved?'PATCH':'POST',root+'/models'+(saved?'/'+saved.id:''),{graph:current,...(saved?{revision:saved.revision}:{})});
      if(alive.current&&projectId.current===project.id&&epoch===draftEpoch.current){
        setSaved(value);
        if(latestGraph.current===current)replaceGraph(displayGraph(value.graph,catalog));
        setModels((old:any[])=>[value,...old.filter(m=>m.id!==value.id)]);
        setMessage('模型已保存 · 修订 '+value.revision);
      }
      return value;
    }catch(e:any){if(alive.current)setError(e.message);return null;}finally{if(alive.current)setBusy(false);}
  }

  function stillCurrent(key:string,epoch:number){
    return alive.current&&projectId.current===project.id&&draftEpoch.current===epoch&&snapshot(latestGraph.current)===key;
  }

  function noticeText(item:{node_id:string;message:string}){
    const label=graph.nodes.find((n:any)=>n.id===item.node_id)?.label||item.node_id;
    return item.message.startsWith(label+' ')?item.message:label+' · '+item.message;
  }

  async function inspect(current:any,definition=current){
    const key=snapshot(current),epoch=draftEpoch.current;
    const check=await api('POST',root+'/models/validate',{graph:definition,probe_engines:true});
    if(!stillCurrent(key,epoch))return null;
    setMessage('');
    setServerIssues(check.issues);
    setLogExpanded(true);
    if(!check.valid){
      if(check.issues[0]?.node_id)setSelected(check.issues[0].node_id);
      return null;
    }
    const review=reviewInputs(current,project,check,key,epoch,lastReview,saved);
    setReviewed(review);
    const notices=[...review.changes,...(check.warnings||[])];
    if(notices.length)setSelected(notices[0].node_id);
    return review;
  }

  async function validate(){
    setBusy(true);setError('');
    try{await inspect(graph);}
    catch(e:any){if(alive.current)setError(e.message);}
    finally{if(alive.current)setBusy(false);}
  }

  const retry=useRef<any>(null);
  async function submitReviewed(targetSaved:any,review:Review){
    if(!stillCurrent(review.key,review.epoch))return;
    setBusy(true);setError('');
    try{
      const {expected_inputs,expected_input_digest}=review.check.input_review;
      const fingerprint=[project.id,targetSaved.id,targetSaved.revision,expected_input_digest].join(':');
      if(retry.current?.fingerprint!==fingerprint)retry.current={fingerprint,key:crypto.randomUUID()};
      const r=await api('POST',root+'/model-runs',{model_id:targetSaved.id,revision:targetSaved.revision,
        request_key:retry.current.key,expected_inputs,expected_input_digest});
      retry.current=null;
      if(alive.current&&projectId.current===project.id){
        setRun(r);
        if(stillCurrent(review.key,review.epoch)){
          setReviewed({...review,baseline:review.current,changes:[]});
          setMessage('模型已提交，正在等待执行。');
        }
        onAuthorizeBrowserRun?.(r.id);
      }
    }catch(e:any){if(alive.current)setError(e.message);}finally{if(alive.current)setBusy(false);}
  }

  async function startFor(targetSaved:any,current:any){
    setBusy(true);setError('');
    try{
      // A displayed graph may have auto-arranged positions. Bind the digest
      // to the exact persisted definition used by the runner.
      const review=await inspect(current,targetSaved.graph);
      if(!review)return;
      const notices=[...review.changes,...(review.check.warnings||[])];
      if(notices.length){
        const hasFixed=notices.some(item=>item.code==='fixed_resource_input');
        setConfirmation({title:review.changes.length?'输入已变化，请确认数据源':hasFixed?'请核对模型输入':'请核对光谱波段',
          message:notices.map(noticeText).join('\n\n'),confirmLabel:'确认并运行',
          action:()=>submitReviewed(targetSaved,review)});
        return;
      }
      await submitReviewed(targetSaved,review);
    }catch(e:any){if(alive.current)setError(e.message);}finally{if(alive.current)setBusy(false);}
  }

  async function start(){
    if(!saved||dirty)return;
    await startFor(saved,graph);
  }

  async function saveAndStart(){
    if(busy||activeRun||!catalog.length||!graph.name.trim()||localIssues.length)return;
    const current=graph,epoch=draftEpoch.current;
    let targetSaved=saved;
    if(!targetSaved||dirty){
      targetSaved=await save();
      if(!targetSaved||!stillCurrent(snapshot(current),epoch))return;
    }
    await startFor(targetSaved,displayGraph(targetSaved.graph,catalog));
  }

  useEffect(()=>{
    if(run&&['succeeded','failed','cancelled'].includes(run.status)){
      setMessage(old=>old==='模型已提交，正在等待执行。'?
        (run.status==='succeeded'?'模型已完成':run.status==='failed'?'模型执行失败，请查看节点诊断':'模型已取消'):old);
    }
  },[run?.id,run?.status]);

  async function cancel(){
    if(!run)return;setBusy(true);
    try{const result=await api('POST',root+'/model-runs/'+run.id+'/cancel');if(alive.current)setRun(result);}catch(e:any){if(alive.current)setError(e.message);}finally{if(alive.current)setBusy(false);}
  }

  function load(model:any){
    requestAction('当前模型有未保存的修改。继续载入会替换画板，是否继续？',()=>{
      draftEpoch.current++;
      replaceGraph(displayGraph(model.graph,catalog),true);
      setSaved(model);setSelected(null);setArmed(null);setMessage('已载入 '+model.graph.name);setError('');setImportWarnings([]);setToolboxImport(null);retry.current=null;
    },dirty&&graph.nodes.length>0);
  }

  function newModel(){
    requestAction('当前模型尚未保存。是否开始新模型？',()=>{
      draftEpoch.current++;
      replaceGraph(emptyGraph(),true);
      setSaved(null);setSelected(null);setArmed(null);setMessage('');setError('');setImportWarnings([]);setToolboxImport(null);
    },dirty&&graph.nodes.length>0);
  }

  function sanitizeImportedGraph(parsed:any){
    const next={...parsed};
    next.nodes=(parsed.nodes||[]).map((n:any)=>{
      if(n.kind==='input')return {...n,layer_id:null};
      if(n.kind!=='tool')return n;
      const t=catalog.find((item:any)=>item.id===n.tool_id),parameters={...n.parameters};
      for(const p of t?.ports||[])delete parameters[p.name];
      for(const slot of t?.reference_lists||[])if(Array.isArray(parameters[slot]))parameters[slot]=parameters[slot].map((row:any)=>{const copy={...row};for(const k of ['id','kind','version','node_id'])delete copy[k];return copy;});
      delete parameters.dataset_id;
      return {...n,parameters};
    });
    return next;
  }

  function applyImportedDesktop(result:any,summaryMsg:string,nextToolbox:any){
    const cleaned=sanitizeImportedGraph(result.graph);
    const warningsList=Array.isArray(result.warnings)?result.warnings:[];
    requestAction('导入模型会替换未保存的画板，是否继续？',()=>{
      draftEpoch.current++;
      replaceGraph(displayGraph(cleaned,catalog),true);
      setSaved(null);setSelected(null);setArmed(null);
      setMessage(summaryMsg);setError('');
      setImportWarnings(warningsList);
      setToolboxImport(nextToolbox);
      if(warningsList.length>0||nextToolbox)setLogExpanded(true);
    },dirty&&graph.nodes.length>0);
  }

  async function importFile(file:File){
    const lower=file.name.toLowerCase();
    try{
      if(lower.endsWith('.model3')||lower.endsWith('.atbx')){
        const isAtbx=lower.endsWith('.atbx');
        if(!isAtbx&&file.size>2*1024*1024){setError('QGIS .model3 模型文件不能超过 2 MiB');return;}
        if(isAtbx&&file.size>4*1024*1024){setError('ArcGIS .atbx 工具箱文件不能超过 4 MiB');return;}
        setBusy(true);setError('');
        let payload:any;let cachedBase64='';
        if(isAtbx){
          cachedBase64=await readFileAsBase64(file);
          payload={filename:file.name,content_base64:cachedBase64};
        }else{
          payload={filename:file.name,content_text:await file.text()};
        }
        const res=await api('POST',root+'/models/import-desktop',payload);
        if(!alive.current)return;
        const sum=res.summary||{};
        const label=isAtbx?'ArcGIS Pro 模型':'QGIS 模型';
        const nextTb=isAtbx&&Array.isArray(res.available_models)&&res.available_models.length>1
          ?{filename:file.name,content_base64:cachedBase64,models:res.available_models,selected:res.selected_model||res.available_models[0].id}
          :null;
        applyImportedDesktop(
          res,
          `已导入${label}（映射 ${sum.mapped_tools??0} 个工具${sum.unmapped_tools?`，未映射 ${sum.unmapped_tools} 个`:''}）。请为输入节点重新选择本工程图层。`,
          nextTb,
        );
        return;
      }
      if(file.size>256*1024){setError('模型文件不能超过 256 KiB');return;}
      const parsed=importGraph(await file.text());
      if(!alive.current)return;
      requestAction('导入模型会替换未保存的画板，是否继续？',()=>{
        const cleaned=sanitizeImportedGraph(parsed);
        draftEpoch.current++;
        replaceGraph(displayGraph(cleaned,catalog),true);
        setSaved(null);setSelected(null);setImportWarnings([]);setToolboxImport(null);
        setMessage('导入成功。请重新选择本工程的输入图层，防止使用其他工程的数据。');setError('');
      },dirty&&graph.nodes.length>0);
    }catch(e:any){if(alive.current)setError(e.message);}finally{if(alive.current)setBusy(false);}
  }

  async function switchToolboxModel(modelId:string){
    if(!toolboxImport||!modelId||busy)return;
    setBusy(true);setError('');
    try{
      const res=await api('POST',root+'/models/import-desktop',{
        filename:toolboxImport.filename,
        content_base64:toolboxImport.content_base64,
        model_name:modelId,
      });
      if(!alive.current)return;
      const sum=res.summary||{};
      const picked=toolboxImport.models.find(m=>m.id===modelId);
      applyImportedDesktop(
        res,
        `已切换导入工具箱模型「${picked?.display_name||modelId}」（映射 ${sum.mapped_tools??0} 个工具${sum.unmapped_tools?`，未映射 ${sum.unmapped_tools} 个`:''}）。请重新选择输入图层。`,
        {...toolboxImport,selected:res.selected_model||modelId},
      );
    }catch(e:any){if(alive.current)setError(e.message);}finally{if(alive.current)setBusy(false);}
  }

  async function exportDesktop(format:'qgis_model3'|'arcgis_atbx'|'arcpy_py'){
    setBusy(true);setError('');
    try{
      const res=await api('POST',root+'/models/export-desktop',{format,graph});
      if(!alive.current)return;
      if(res.content_base64)fileDownloadBase64(res.content_base64,res.filename,res.media_type||'application/zip');
      else if(typeof res.content_text==='string')fileDownload(res.content_text,res.filename,res.media_type||'text/plain');
      const warningsList=Array.isArray(res.warnings)?res.warnings:[];
      setImportWarnings(warningsList);
      setMessage('已导出 '+res.filename);
      if(warningsList.length>0)setLogExpanded(true);
    }catch(e:any){if(alive.current)setError(e.message);}finally{if(alive.current)setBusy(false);}
  }

  function maximize(){
    const e=floating.current;if(!e)return;
    if(maximized){Object.assign(e.style,normalRect.current);setMaximized(false);}
    else{normalRect.current={left:e.style.left,top:e.style.top,width:e.style.width,height:e.style.height};Object.assign(e.style,{left:'0px',top:'0px',width:'100%',height:'100%'});setMaximized(true);setMinimized(false);}
  }

  function close(){
    requestAction('模型尚未保存。关闭后本次草稿仍保留在当前浏览器窗口，是否关闭？',onClose,dirty&&graph.nodes.length>0);
  }

  function historyAction(forward:boolean){
    if(busy)return;
    if(forward)redo();else undo();
    setArmed(null);setError('');
  }

  const statuses=useMemo(()=>sameRun?Object.fromEntries(run.steps.map((s:any)=>[s.id,stepStatus(s)])):{},[sameRun,run]);
  const rawStepStatuses=useMemo(()=>sameRun?Object.fromEntries(run.steps.map((s:any)=>[s.id,s.status])):{},[sameRun,run]);
  const outputsByNode=useMemo(()=>sameRun?Object.fromEntries((run.outputs||[]).map((o:any)=>[o.node_id,o])):{},[sameRun,run]);
  const notices=currentReview?[...currentReview.changes,...(currentReview.check.warnings||[])]:[];
  const logMessage=inputsUpdated?'输入图层已更新，请重新检查':message||(serverIssues.length?'检查未通过，请修正下面的问题':!currentReview?''
    :notices.length?'有 '+notices.length+' 项需要核对，运行前请确认':'检查通过，可以运行');
  const showLogBody=logExpanded||Boolean(error||run?.error||issues.length||importWarnings.length||toolboxImport||activeRun||run?.outputs?.length);

  return <section
    ref={floating}
    className={'gs-model-builder'+(minimized?' minimized':'')+(compact?' compact':'')}
    data-workspace-panel={embedded||undefined}
    role={embedded?'region':'dialog'}
    aria-label="地理处理模型构建器"
    onKeyDown={event=>{
      if(!(event.ctrlKey||event.metaKey)||event.defaultPrevented||(event.target as HTMLElement).closest?.('input,textarea,select,[contenteditable=true]'))return;
      const k=event.key.toLowerCase();
      if(k==='z'||k==='y'){
        event.preventDefault();
        historyAction(k==='y'||event.shiftKey);
      }else if(k==='d'&&selectedIds.length){
        event.preventDefault();
        handleDuplicateNodes(selectedIds);
      }
    }}
    style={minimized?{height:52}:undefined}
  >
    {!embedded&&<header {...header}>
      <h2>多引擎空间建模工作室</h2>
      <span>{dirty?'未保存':'已保存'} · {graph.nodes.length} 节点{(graph.groups?.length||0)>0?` · ${graph.groups.length} 分组`:''}</span>
      {onToggleAssistant&&<button className="gs-model-assistant" aria-pressed={assistantOpen} onClick={onToggleAssistant}>GIS 助手</button>}
      <div className="gs-model-title-actions">
        <button aria-label={minimized?'恢复模型窗口':'最小化模型窗口'} onClick={()=>setMinimized(!minimized)}>{minimized?'□':'−'}</button>
        <button aria-label={maximized?'还原模型窗口':'最大化模型窗口'} onClick={maximize}>{maximized?'▣':'□'}</button>
        <button aria-label="关闭模型构建器" onClick={close}>×</button>
      </div>
    </header>}

    {!minimized&&<>
      <div className="gs-model-toolbar">
        <div className="gs-model-toolbar-group">
          {embedded&&<strong style={{fontSize:12}}>多引擎空间建模工作室</strong>}
          <button aria-expanded={paletteOpen} onClick={()=>{setPaletteOpen(v=>!v);if(compact)setInspectorOpen(false);}}>节点栏</button>
          <input aria-label="模型名称" value={graph.name} maxLength={200} onChange={e=>setGraph((g:any)=>({...g,name:e.target.value}),{coalesce:'model-name'})}/>
          {embedded&&<span className="gs-model-status-pill" title={(dirty?'未保存':'已保存')+' · '+graph.nodes.length+' 节点'}><i className={'gs-model-status-dot'+(dirty?' dirty':'')} aria-hidden="true"/>{dirty?'未保存':'已保存'}<span className="gs-model-status-count"> · {graph.nodes.length} 节点</span></span>}
          <select aria-label="载入保存的模型" title="载入工程中已保存的模型" value={saved?.id||''} onChange={e=>{const m=models.find(m=>m.id===e.target.value);if(m)load(m);}}>
            <option value="">载入模型…</option>
            {models.map(m=><option key={m.id} value={m.id}>{m.graph.name} · r{m.revision}</option>)}
          </select>
        </div>
        <span className="gs-model-toolbar-sep" aria-hidden="true"/>
        <div className="gs-model-toolbar-group">
          <button onClick={()=>void save()} disabled={busy||!graph.name.trim()}>保存</button>
          <button aria-label="撤销模型修改" title="撤销 (Ctrl+Z)" disabled={busy||!canUndo} onClick={()=>historyAction(false)}>↶</button>
          <button aria-label="重做模型修改" title="重做 (Ctrl+Y)" disabled={busy||!canRedo} onClick={()=>historyAction(true)}>↷</button>
          <button onClick={()=>edit(g=>arrangeGraph(g,catalog))}>自动排列</button>
          <button onClick={()=>void validate()} disabled={busy||!catalog.length}>检查</button>
          <div className="gs-model-file-menu">
            <WorkbenchMenu label="文件" accessibleLabel="模型文件操作">
              <button onClick={newModel} disabled={busy}>新建</button>
              <button onClick={()=>upload.current?.click()} disabled={busy}>导入</button>
              <button onClick={()=>fileDownload(JSON.stringify(graph,null,2),graph.name+'.geospace.model.json')}>导出</button>
              <button onClick={()=>{
                const inputs=inputBaseline(graph,project,lastReview,saved).baseline.refs;
                fileDownload(pythonModelScript(graph,project.id,inputs),graph.name+'.py','text/x-python');
              }}>Python 脚本</button>
              <hr/>
              <button onClick={()=>void exportDesktop('qgis_model3')} disabled={busy||!graph.nodes.length}>导出 QGIS (.model3)</button>
              <button onClick={()=>void exportDesktop('arcgis_atbx')} disabled={busy||!graph.nodes.length}>导出 ArcGIS (.atbx)</button>
              <button onClick={()=>void exportDesktop('arcpy_py')} disabled={busy||!graph.nodes.length}>导出 ArcPy (.py)</button>
              {saved&&<><hr/><button className="gs-model-danger" disabled={busy} onClick={()=>requestAction('删除工程中保存的模型？运行记录和当前画板会保留。',async()=>{try{await api('DELETE',root+'/models/'+saved.id+'?revision='+saved.revision);setModels(old=>old.filter(m=>m.id!==saved.id));draftEpoch.current++;setSaved(null);}catch(e:any){setError(e.message);}})}>删除保存副本</button></>}
            </WorkbenchMenu>
          </div>
        </div>
        <div className="gs-model-toolbar-group gs-model-toolbar-end">
          <button className="gs-primary" onClick={()=>void saveAndStart()} disabled={busy||!!activeRun||!catalog.length||!graph.name.trim()||!!localIssues.length} title={localIssues.length?'先修正画板问题':'保存校验并直接运行工作流'}>{busy?'处理中…':'▶ 保存并运行'}</button>
          <button onClick={()=>void start()} disabled={busy||dirty||!!activeRun||!catalog.length||!!localIssues.length} title={dirty?'先保存当前模型，再运行':localIssues.length?'先修正画板问题':'运行保存的模型'}>▶ 运行</button>
          {activeRun&&<button onClick={()=>void cancel()} disabled={busy}>取消</button>}
          <button aria-expanded={inspectorOpen} onClick={()=>{setInspectorOpen(v=>!v);if(compact)setPaletteOpen(false);}}>属性面板</button>
          {embedded&&onToggleAssistant&&<button className="gs-model-assistant" aria-label="切换GIS助手栏" aria-pressed={assistantOpen} onClick={onToggleAssistant}>GIS 助手</button>}
          {embedded&&headerActions}
        </div>
      </div>

      <div className="gs-model-body">
        <aside className="gs-model-palette" style={{width:paletteWidth,display:paletteOpen?undefined:'none'}}>
          <h3>数据与节点</h3>
          <div className="gs-model-add">
            <button onClick={()=>add('input')}>＋ 输入</button>
            <button onClick={()=>add('param',{value_type:'number',value:0,label:'共享参数'})}>＋ 参数</button>
            <button onClick={()=>add('output')}>＋ 输出</button>
          </div>
          <div className="gs-model-add gs-model-add-org">
            <button onClick={()=>add('group')}>＋ 分组框</button>
            <button onClick={()=>add('note')}>＋ 备注</button>
          </div>

          {usableLayers.length>0&&<details className="gs-model-layers-tray" open>
            <summary>工程图层 ({usableLayers.length})<small>可拖入画布</small></summary>
            <div className="gs-model-layer-chips">
              {usableLayers.map((layer:any)=>{
                const kind=contents[layer.id]?.kind;
                return <button
                  key={layer.id}
                  type="button"
                  draggable
                  className="gs-model-layer-chip"
                  title="点击或拖入画布创建已绑定的输入节点"
                  onDragStart={e=>{e.dataTransfer.setData('application/x-geospace-layer',layer.id);e.dataTransfer.effectAllowed='copy';}}
                  onClick={()=>add('input',{layer_id:layer.id,label:layer.name})}
                >
                  <span className="gs-model-search-dot" data-kind={kind}/>
                  <span>{layer.name}</span>
                  <em>{kind==='raster'?'栅格':'矢量'}</em>
                </button>;
              })}
            </div>
          </details>}

          {processing.qgis&&<ProcessingLibrary {...processing} add={add} template={template}/>}
          {processing.error&&<p role="alert">{processing.error}</p>}
          <input aria-label="搜索模型工具" placeholder="搜索工具…" value={search} onChange={e=>setSearch(e.target.value)}/>
          {!catalog.length&&<p>正在读取工具协议…</p>}
          <ToolCatalogTree
            compact
            draggableTools
            entries={filterToolCatalog(createToolCatalog(catalog.filter(t=>t.id!=="qgis.run"),{splitQueries:false}),search)}
            searching={Boolean(search.trim())}
            onRun={tool=>add('tool',tool)}
          />
          <p className="gs-model-palette-note">{catalog.length} 个已注册工具。支持点击添加或拖拽至画布。</p>
        </aside>

        {!compact&&paletteOpen&&<PanelResize axis="horizontal" label="调整模型工具库宽度" value={paletteWidth} min={175} max={360} onChange={setPaletteWidth}/>}

        <ModelCanvas
          graph={graph}
          catalog={catalog}
          layers={project.layers}
          contents={contents}
          cloudScenes={cloudScenes}
          layerKinds={layerKinds}
          issues={issues}
          selected={selected}
          selectedIds={selectedIds}
          armed={armed}
          statuses={statuses}
          rawStepStatuses={rawStepStatuses}
          outputsByNode={outputsByNode}
          viewportRef={viewportRef}
          onSelect={handleSelect}
          onSelectMany={setSelectedIds}
          onMoveNodes={moveNodes}
          onChangeNode={changeNode}
          onArm={setArmed}
          onConnect={connect}
          onDisconnect={disconnect}
          onRemoveEdge={(id:string)=>setGraph((g:any)=>({...g,edges:g.edges.filter((e:any)=>e.id!==id)}))}
          onRemoveNodes={deleteNodes}
          onDuplicateNodes={handleDuplicateNodes}
          onSpawnFromMenu={spawnFromMenu}
          onSpawnInputForPort={spawnInputForPort}
          onExtractParam={handleExtractParam}
          onKeep={keep}
          onOpenInspector={(id:string)=>{setSelected(id);setInspectorOpen(true);if(compact)setPaletteOpen(false);}}
          onUpdateGroup={(id:string,patch:any,movedNodes?:Record<string,{x:number;y:number}>|null,options?:{coalesce?:string})=>{
            setGraph((g:any)=>{
              let next=updateGroup(g,id,patch);
              if(movedNodes)next={...next,nodes:next.nodes.map((n:any)=>movedNodes[n.id]?{...n,position:movedNodes[n.id]}:n)};
              return next;
            },options);
          }}
          onRemoveGroup={(id:string)=>edit(g=>removeGroup(g,id))}
          onWrapGroup={(ids:string[])=>edit(g=>wrapNodesInGroup(g,ids,catalog))}
          onUpdateNote={(id:string,patch:any,options?:{coalesce?:string})=>edit(g=>updateNote(g,id,patch),options)}
          onRemoveNote={(id:string)=>edit(g=>removeNote(g,id))}
          onShowResult={onShowResult}
          onDownloadArtifact={(o:any)=>download('/v1/artifacts/'+o.artifact_id,o.name+'.json').catch((e:any)=>setError(e.message))}
          onError={setError}
        />

        {!compact&&inspectorOpen&&<PanelResize axis="horizontal" label="调整模型参数栏宽度" value={inspectorWidth} min={220} max={440} direction={-1} onChange={setInspectorWidth}/>}

        <aside className="gs-model-inspector" style={{width:inspectorWidth,display:inspectorOpen?undefined:'none'}}>
          <ModelInspector
            key={selected||'empty'}
            node={node}
            graph={graph}
            catalog={catalog}
            project={{...project,earthengine_scenes:cloudScenes}}
            contents={contents}
            issues={issues}
            onChange={changeNode}
            onConnect={connect}
            onDisconnect={disconnect}
            onBranch={branch}
            onDelete={(id:string)=>deleteNodes([id])}
            onKeep={keep}
            onCloseInspector={()=>setInspectorOpen(false)}
            onSelectNode={(id:string)=>setSelected(id)}
          />
        </aside>
      </div>

      <footer className={'gs-model-log'+(showLogBody?' expanded':' collapsed')}>
        <div className="gs-model-log-heading">
          <strong>{run?run.graph.name+' · '+statusNames[run.status]:'检查与执行记录'}</strong>
          {!showLogBody&&logMessage&&<span className="gs-model-log-summary">{logMessage}</span>}
          <select aria-label="选择模型执行记录" value={run?.id||''} onChange={e=>{setRun(runs.find(r=>r.id===e.target.value)||null);if(e.target.value)setLogExpanded(true);}}>
            <option value="">选择执行记录…</option>
            {runs.map(r=><option value={r.id} key={r.id}>{r.graph.name} · {statusNames[r.status]} · {new Date(r.created_at).toLocaleTimeString()}</option>)}
          </select>
          {run&&<MaskVerification key={run.id} project={project} run={run} contents={contents}/>}
          <button type="button" className="gs-model-log-toggle" onClick={()=>setLogExpanded(v=>!v)}>{showLogBody?'收起':'展开'}</button>
        </div>
        {showLogBody&&<div className="gs-model-log-content" aria-live="polite">
          {error&&<p role="alert" className="gs-model-error">{error}</p>}
          {logMessage&&<p>{logMessage}</p>}
          {toolboxImport&&toolboxImport.models.length>1&&<div className="gs-model-toolbox-picker">
            <label>工具箱模型：
              <select aria-label="选择工具箱中的模型" disabled={busy} value={toolboxImport.selected} onChange={e=>void switchToolboxModel(e.target.value)}>
                {toolboxImport.models.map(m=><option key={m.id} value={m.id}>{m.display_name}</option>)}
              </select>
            </label>
          </div>}
          {importWarnings.length>0&&<ul className="gs-model-warnings" aria-label="桌面模型兼容提示">
            {importWarnings.map((w,idx)=><li key={idx}>{w}</li>)}
          </ul>}
          {run?.error&&<p role="alert" className="gs-model-error">{run.error}</p>}
          {issues.slice(0,12).map((i:any,index:number)=><button key={index} className="gs-model-issue" onClick={()=>i.node_id&&setSelected(i.node_id)}>{i.node_id?graph.nodes.find((n:any)=>n.id===i.node_id)?.label+'：':''}{i.message}</button>)}
          {notices.length>0&&<ul className="gs-model-warnings" aria-label="运行前核对">
            {notices.map((item,i)=><li key={i}><button type="button" className="gs-model-notice"
              onClick={()=>{setSelected(item.node_id);setInspectorOpen(true);}}>{noticeText(item)}</button></li>)}
          </ul>}
          {currentReview&&<EngineReview graph={graph} plan={currentReview.check.engine_plan} order={currentReview.check.order}/>}
          {run&&<div className="gs-model-step-log">{run.steps.map((s:any)=><span key={s.id}>{run.graph.nodes.find((n:any)=>n.id===s.id)?.label||s.id} · {stepStatus(s)}<EngineReceipt step={s} plan={run.engine_plan?.[s.id]}/></span>)}</div>}
          {run?.outputs.map((o:any)=><div className="gs-model-output-result" key={o.node_id}><span>✓ {o.name} · {o.layer_id?'已加入地图':'文件成果'}</span>{o.layer_id&&onShowResult&&<button onClick={()=>onShowResult(o.layer_id)}>查看结果</button>}{o.artifact_id&&<button onClick={()=>download('/v1/artifacts/'+o.artifact_id,o.name+'.json').catch((e:any)=>setError(e.message))}>下载成果</button>}</div>)}
          {!run&&!issues.length&&!logMessage&&<p>可在节点卡片内调整参数与连线。点击「▶ 保存并运行」会先检查模型和输入。</p>}
        </div>}
      </footer>
    </>}
    {confirmation&&<ModelConfirmation message={confirmation.message} title={confirmation.title} confirmLabel={confirmation.confirmLabel} onConfirm={confirmAction} onCancel={()=>setConfirmation(null)}/>}
    <input ref={upload} type="file" accept=".json,.model3,.atbx" hidden onChange={e=>{const f=e.target.files?.[0];if(f)void importFile(f);e.target.value='';}}/>
  </section>;
}
