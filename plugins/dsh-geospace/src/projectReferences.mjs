import {withDeadline} from '@geospace/gis-core/client';
const sourceName='geospace';
const validId=value=>typeof value==='string'&&/^[A-Za-z0-9-]{1,128}$/.test(value);
const validVersion=value=>typeof value==='string'&&/^(?:sha256:[a-f0-9]{64}|[A-Za-z0-9-]{1,128})$/.test(value);
async function request(body,signal,fetcher){
 return withDeadline(async activeSignal=>{
  const response=await fetcher('/api/geospace/references',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body),signal:activeSignal});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||'工程引用不可用，请重新选择');
  return data;
 },signal,12000);
}
function decode(value){
 if(typeof value!=='string'||value.length>2000)throw new Error('工程引用格式无效');
 const decoded=JSON.parse(value),{session_id,project_id,type,id,version,indices}=decoded;
 if(Object.keys(decoded).some(key=>!['session_id','project_id','type','id','version',...(type==='selection'?['indices']:[])].includes(key))||typeof session_id!=='string'||!session_id||session_id.length>128||![project_id,id].every(validId)||!validVersion(version)||!['layer','task','selection'].includes(type))throw new Error('工程引用格式无效');
 if(type==='selection'&&(!Array.isArray(indices)||!indices.length||indices.length>20||new Set(indices).size!==indices.length||indices.some(index=>!Number.isSafeInteger(index)||index<0||index>9999)))throw new Error('选中要素序号无效');
 return {session_id,project_id,type,id,version,...(type==='selection'?{indices}:{})};
}
export function createReferenceFeedback(){
 const messages=new Map(),listeners=new Map();
 return {
  publish(sessionId,message){messages.set(sessionId,message);for(const listener of listeners.get(sessionId)||[])listener(message);},
  subscribe(sessionId,listener){let group=listeners.get(sessionId);if(!group){group=new Set();listeners.set(sessionId,group);}group.add(listener);listener(messages.get(sessionId)||'');return ()=>{group.delete(listener);if(!group.size)listeners.delete(sessionId);};},
  clear(){messages.clear();listeners.clear();}
 };
}
export function createProjectReferenceSource(fetcher=(...args)=>globalThis.fetch(...args),feedback){
 return {
  trigger:'@',name:sourceName,order:-10,showGroupTitle:false,
  async candidates(session,{query,quoted,signal}){
   if(quoted)return [];
   const data=await request({session_id:session.sessionId,action:'list'},signal,fetcher);
   signal?.throwIfAborted();
   const search=query.normalize('NFKC').toLocaleLowerCase();
   const items=(data.references||[]).filter(item=>(item.name+' '+item.kind+' '+(item.tool_id||'')).normalize('NFKC').toLocaleLowerCase().includes(search)).slice(0,100);
   return items.map((item,index)=>({
    name:items.filter(other=>other.name===item.name).length>1?item.name+'（'+(index+1)+'）':item.name,icon:'file',section:item.type==='layer'?'当前工程 · 图层与文件':'当前工程 · 分析成果',
    description:item.type==='layer'?((item.kind==='wms'?'WMS 在线地图':item.kind==='raster'?'栅格':'矢量')+' · '+(item.metadata?.crs||'坐标系见元数据')+(item.metadata?.count?' · '+item.metadata.count+' 波段':item.metadata?.feature_count!==undefined?' · '+item.metadata.feature_count+' 要素':'')):'已完成的分析成果',
    value:JSON.stringify({session_id:session.sessionId,project_id:item.project_id,type:item.type,id:item.id,version:item.version})
   }));
  },
  onPick({candidate,session}){
   const value=decode(candidate.value);
   if(value.session_id!==session.sessionId)throw new Error('引用来自其他会话，请重新选择');
   feedback?.publish(session.sessionId,'');
   return {insert:{source:sourceName,ref:candidate.value,label:candidate.label||candidate.name,appearance:'file',clipboardText:'@GIS('+candidate.value+')'}};
  },
  codec:{
   clipboardText(ref){decode(ref);return '@GIS('+ref+')';},
   async serialize(ref,signal){
    const {session_id,...reference}=decode(ref);
    try{
     const value=await request({session_id,action:'resolve',reference},signal,fetcher);
     if(typeof value.display_text!=='string'||!value.display_text)throw new Error('GIS 引用显示协议不兼容，请更新插件并重启 DSH');
     feedback?.publish(session_id,'');return value.display_text;
    }catch(error){if(!signal?.aborted)feedback?.publish(session_id,error.message||'GIS 引用校验失败');throw error;}
   }
  }
 };
}
export function openProjectReferences(ctx,sessionId,inputActions){
 const scoped=ctx.sessions.scope(sessionId);
 if(!scoped||!inputActions)throw new Error('此会话输入框尚未就绪');
 const span=inputActions.captureInsertion();
 ctx.inputTriggers.sessionOf(scoped).toggleSource(sourceName,{trigger:'@',query:'',quoted:false,position:span.start===0?'leading':'inline',span});
}
export function insertSelectionReference(ctx,sessionId,inputActions,item){
 const scoped=ctx.sessions.scope(sessionId);
 if(!scoped)return false;
 const {name,...data}=item,ref=JSON.stringify(decode(JSON.stringify({session_id:sessionId,...data})));
 return Boolean(scoped.bail(scoped,'slash/input-insert-reference',{
  reference:{source:sourceName,ref,label:name+' · '+item.indices.length+' 个要素',appearance:'file',clipboardText:'@GIS('+ref+')'},
  span:inputActions.captureInsertion()
 }));
}
// DSH persists the clipboard projection. Restore source-owned chips through the
// public revision-guarded event, never replace the draft or mutate its editor.
export async function restoreGisDraftReferences(ctx,sessionId,input,signal,fetcher=(...args)=>globalThis.fetch(...args)){
 if(!input||!['plain','claimed'].includes(input.phase))return;
 const matches=[...input.draft.matchAll(/@GIS\((\{[^{}]*\})\)/g)].filter(match=>{
  const occurrence=(input.occurrences||[]).find(item=>item.offset===match.index&&item.source===sourceName);
  if(!occurrence)return true;
  try{return decode(occurrence.ref).session_id!==sessionId;}catch{return false;}
 });
 if(!matches.length)return;
 const scoped=ctx.sessions.scope(sessionId);if(!scoped)return;
 const blocks=ctx.conversation.blocks,block={reason:'正在恢复工程数据引用…'};
 const previous=blocks.storeFor(sessionId).getSnapshot();if(previous===undefined)blocks.set(sessionId,block);
 try{
  let catalog;
  try{catalog=await request({session_id:sessionId,action:'list'},signal,fetcher);}catch(error){if(signal?.aborted)throw error;catalog={references:[]};}
  signal?.throwIfAborted();
  for(const match of matches){
   let ref;try{ref=decode(match[1]);}catch{continue;}
   ref.session_id=sessionId; // Pasted references must validate against the receiving Session.
   const item=(catalog.references||[]).find(value=>value.project_id===ref.project_id&&value.type===(ref.type==='selection'?'layer':ref.type)&&value.id===ref.id&&value.version===ref.version);
   const encoded=JSON.stringify(ref);
   const start=match.index-(input.occurrences||[]).filter(item=>item.offset<match.index).reduce((count,item)=>count+item.length-1,0);
   const label=item?item.name+(ref.type==='selection'?' · '+ref.indices.length+' 个要素':''):'失效的工程引用';
   const applied=scoped.bail(scoped,'slash/input-insert-reference',{reference:{source:sourceName,ref:encoded,label,appearance:'file',clipboardText:'@GIS('+encoded+')'},span:{start,end:start+match[0].length,draftRev:input.draftRev}});
   // One edit advances the revision. The next hook invocation restores the rest.
   if(applied)break;
  }
 }finally{if(blocks.storeFor(sessionId).getSnapshot()===block)blocks.set(sessionId,undefined);}
}
