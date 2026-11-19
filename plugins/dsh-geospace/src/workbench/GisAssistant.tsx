import React,{useEffect,useRef,useState} from 'react';
import type {Project} from '@geospace/gis-core/client';
import type {AssistantDraft} from '@geospace/gis-core/workbench';
import {openProjectSession} from '../projectSession.mjs';
import {insertSelectionReference} from '../projectReferences.mjs';
export function EmbeddedChatView({renderSlot,inputActions,actions,bindDraftPersistence,bindDraftMirror,useInput,useStore}:any){
 // The replacement View owns the same draft binding as the native View.
 // New DSH persists semantic reference chips; older DSH mirrors plain text.
 const input=useInput?.((value:any)=>value),stored=useStore?.((value:any)=>value.draft);
 useEffect(()=>{
  if(bindDraftPersistence){const dispose=bindDraftPersistence(actions.setDraft);inputActions.persistDraft();return dispose;}
  if(bindDraftMirror){if(input?.draft===''&&stored)inputActions.setDraft(stored);return bindDraftMirror(actions.setDraft);}
 },[inputActions]);
 return <div className="gs-native-chat-view">{renderSlot('conversation.session',{view:'chat'})}</div>;
}
function NoWidthControls(){return null;}
// Called by the DSH renderer in the explicit GIS SessionProvider, never the global current session.
export function ScopedGisConversation({useSession,useInput,inputActions,renderFactorySlot,sessionId,onOpenFull,onReference,subscribeReferenceError,restoreDraftReferences,agentDraft,onSelectionReference}:any){
 const session=useSession((value:any)=>value);
 const input=useInput?.((value:any)=>value),[error,setError]=useState('');
 useEffect(()=>subscribeReferenceError?.(sessionId,setError),[sessionId,subscribeReferenceError]);
 useEffect(()=>{if(!restoreDraftReferences)return;const abort=new AbortController();Promise.resolve(restoreDraftReferences(sessionId,input,abort.signal)).catch(error=>{if(!abort.signal.aborted)setError(error.message);});return()=>abort.abort();},[sessionId,input?.draftRev,input?.phase,restoreDraftReferences]);
 const consumedDraft=useRef({id:'',index:0});
 useEffect(()=>{
  if(!agentDraft?.id||!inputActions||session.removed||['adjudicating','submitting'].includes(input?.phase))return;
  if(consumedDraft.current.id!==agentDraft.id)consumedDraft.current={id:agentDraft.id,index:0};
  const current=consumedDraft.current;
  try{
   if(agentDraft.references?.length){
    const item=agentDraft.references[current.index];
    if(item&&onSelectionReference?.(sessionId,inputActions,item))current.index++;
   }else if(agentDraft.text&&!current.index){
    current.index++;
    inputActions.setDraft([input?.draft,agentDraft.text].filter(Boolean).join('\n\n'));
   }
  }catch(reason:any){setError(reason.message);}
 },[agentDraft?.id,inputActions,input?.phase,input?.draftRev,session.removed]);
 const locked=session.removed||input?.phase==='adjudicating'||input?.phase==='submitting';
 return <><div className="gs-assistant-status"><span>{session.running?'助手处理中':session.removed?'会话已移除':'DSH 会话 · 当前工程'}</span><button type="button" onClick={()=>onOpenFull(sessionId)}>完整会话 ↗</button></div>{onReference&&<div className="gs-reference-toolbar"><button type="button" disabled={locked||!inputActions} onMouseDown={event=>event.preventDefault()} onClick={()=>{try{onReference(sessionId,inputActions);setError('');}catch(e:any){setError(e.message);}}}>引用工程数据</button><button type="button" disabled={locked||session.running||Boolean(input?.draft?.trim())} title="填写目标后发送；助手生成模型草稿供审查" onClick={()=>inputActions.setDraft('请为当前 GIS 工程生成一个分析模型。先读取工程数据和模型工具目录，明确坐标系、分辨率与单位，校验通过后保存到模型构建器供我审查，暂不执行。分析目标：')}>生成分析模型</button><span>输入 @ 引用文件；输入框附件按钮可选择文件</span></div>}{error&&<p className="gs-error" role="alert">{error}</p>}<div className="gs-native-conversation">{renderFactorySlot('conversation.content',{variant:'embedded',phase:'active',hero:false},{slots:{views:EmbeddedChatView,widthControls:NoWidthControls},fallback:<p role="alert">DSH 对话组件尚未加载，请重新打开助手。</p>})}</div></>;
}
export function GisAssistant({ctx,project,SessionProvider,renderSlot,signal,onReference,subscribeReferenceError,restoreDraftReferences,agentDraft}:{agentDraft?:AssistantDraft;ctx:any;project:Project|null;SessionProvider:any;renderSlot:any;signal?:AbortSignal;onReference?:(id:string,actions:any)=>void;subscribeReferenceError?:any;restoreDraftReferences?:any}){
 const [state,setState]=useState<any>({phase:'idle'}),[retry,setRetry]=useState(0);
 useEffect(()=>{
  if(!project){setState({phase:'idle'});return;}
  const abort=new AbortController(),cancel=()=>abort.abort();let held:any;
  if(signal?.aborted)abort.abort();else signal?.addEventListener('abort',cancel,{once:true});
  setState({phase:'loading',projectId:project.id});
  openProjectSession(ctx,{projectId:project.id,signal:abort.signal}).then(result=>{if(abort.signal.aborted){result.reference.release();return;}held=result.reference;setState({phase:'ready',projectId:project.id,...result});}).catch(error=>{if(!abort.signal.aborted)setState({phase:'error',projectId:project.id,error:error.message||'GIS助手连接失败'});});
  return()=>{abort.abort();signal?.removeEventListener('abort',cancel);held?.release();};
 },[ctx,project?.id,retry,signal]);
 const retryButton=<button type="button" onClick={()=>setRetry(value=>value+1)}>重新连接助手</button>;
 if(!project)return <div className="gs-assistant-notice"><p>新建或选择GIS工程后，在这里直接与助手对话。</p></div>;
 if(state.projectId!==project.id||state.phase==='loading'||state.phase==='idle')return <div className="gs-assistant-notice" role="status">正在载入当前工程的对话…</div>;
 if(state.phase==='error')return <div className="gs-assistant-notice"><p className="gs-error" role="alert">{state.error}</p>{retryButton}</div>;
 return <SessionProvider session={state.reference} empty={()=> <div className="gs-assistant-notice"><p role="alert">会话已不可用，重新连接可恢复或新建当前工程的对话。</p>{retryButton}</div>}>{renderSlot('geospace.assistant',{onOpenFull:(id:string)=>ctx.uiWorkspace.openSession(id),onReference,subscribeReferenceError,restoreDraftReferences,agentDraft,onSelectionReference:(id:string,actions:any,item:any)=>insertSelectionReference(ctx,id,actions,item)})}</SessionProvider>;
}
