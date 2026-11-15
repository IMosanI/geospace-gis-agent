import React from 'react';
import { Workbench } from '@geospace/gis-core/workbench';
import type { Project } from '@geospace/gis-core/client';
import styles from '@geospace/gis-core/styles';
import {registerAssistantSlots} from './assistantSlots.mjs';
import {GisAssistant,ScopedGisConversation} from './workbench/GisAssistant';
import {createProjectReferenceSource,createReferenceFeedback,openProjectReferences,restoreGisDraftReferences} from './projectReferences.mjs';
import {loadExtensionSnapshot,extensionEnabled,createAdaptivePoll,POLL_DELAYS} from '@geospace/gis-core/client';

export const inject = ['slots', 'sessions', 'conversation', 'uiWorkspace', 'uiSession', 'uiConversation', 'inputTriggers'];
export function apply(ctx: any) {
  const abort = new AbortController();
  const feedback=createReferenceFeedback();
  const restoreDraftReferences=(id:string,input:any,signal:AbortSignal)=>restoreGisDraftReferences(ctx,id,input,signal);
  ctx.effect(()=>{
    let dispose:(()=>void)|undefined,active=true,sequence=0;
    const controller=new AbortController();
    const update=async()=>{
      const token=++sequence;
      try{
        const snapshot=await loadExtensionSnapshot(controller.signal);
        if(!active||token!==sequence)return;
        if(extensionEnabled(snapshot,'assistant.gis'))dispose??=ctx.inputTriggers.registerSource(createProjectReferenceSource(undefined,feedback));
        else if(dispose){dispose();dispose=undefined;feedback.clear();}
      }catch{/* A transient Host disconnection retains the current reference source. */}
    };
    const poll=createAdaptivePoll({run:update,delay:()=>document.hidden?POLL_DELAYS.hidden:POLL_DELAYS.idle});
    const wake=()=>{if(!document.hidden)poll.wake();};
    void update();window.addEventListener('focus',wake);
    return ()=>{active=false;controller.abort();poll.stop();window.removeEventListener('focus',wake);dispose?.();feedback.clear();};
  },'geospace: project references');
  ctx.effect(() => { const style = document.createElement('style'); style.dataset.geospace = 'true'; style.textContent = styles; document.head.appendChild(style); return () => { abort.abort(); style.remove(); }; });
  function Panel({SessionProvider,renderSlot}:any) {return <Workbench renderAssistant={(project,context)=><GisAssistant agentDraft={context?.agentDraft} ctx={ctx} project={project} SessionProvider={SessionProvider} renderSlot={renderSlot} signal={abort.signal} onReference={(id:string,actions:any)=>openProjectReferences(ctx,id,actions)} subscribeReferenceError={feedback.subscribe} restoreDraftReferences={restoreDraftReferences}/>}/>;}
  function Icon({ size }: any) { return <span style={{ fontSize: size || 16, fontWeight: 700 }}>◎</span>; }
  registerAssistantSlots(ctx,Panel,ScopedGisConversation,Icon);
}
