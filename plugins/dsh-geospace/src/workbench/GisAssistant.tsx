import React,{useEffect,useState} from 'react';
import type {Project} from './api';
import {openProjectSession} from '../projectSession.mjs';
export function EmbeddedChatView({renderSlot}:any){return renderSlot('conversation.session',{view:'chat'});}
function NoWidthControls(){return null;}
// Called by the DSH renderer in the explicit GIS SessionProvider, never the global current session.
export function ScopedGisConversation({useSession,renderFactorySlot,sessionId,onOpenFull}:any){
 const session=useSession((value:any)=>value);
 return <><div className="gs-assistant-status"><span>{session.running?'助手处理中':session.removed?'会话已移除':'DSH 会话 · 当前工程'}</span><button type="button" onClick={()=>onOpenFull(sessionId)}>完整会话 ↗</button></div><div className="gs-native-conversation">{renderFactorySlot('conversation.content',{variant:'embedded',phase:'active',hero:false},{slots:{views:EmbeddedChatView,widthControls:NoWidthControls},fallback:<p role="alert">DSH 对话组件尚未加载，请重新打开助手。</p>})}</div></>;
}
export function GisAssistant({ctx,project,SessionProvider,renderSlot,signal}:{ctx:any;project:Project|null;SessionProvider:any;renderSlot:any;signal?:AbortSignal}){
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
 return <SessionProvider session={state.reference} empty={()=> <div className="gs-assistant-notice"><p role="alert">会话已不可用，重新连接可恢复或新建当前工程的对话。</p>{retryButton}</div>}>{renderSlot('geospace.assistant',{onOpenFull:(id:string)=>ctx.uiWorkspace.openSession(id)})}</SessionProvider>;
}
