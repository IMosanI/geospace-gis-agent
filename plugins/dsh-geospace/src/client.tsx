import React from 'react';
import { Workbench } from './workbench/Workbench';
import type { Project } from './workbench/api';
import mapCss from 'ol/ol.css';
import globeCss from 'maplibre-gl/dist/maplibre-gl.css';
import floatingCss from './workbench/floatingWindow.css';
import layoutCss from './workbench/layout.css';
import css from './workbench/styles.css';
import {registerAssistantSlots} from './assistantSlots.mjs';
import {GisAssistant,ScopedGisConversation} from './workbench/GisAssistant';
import modelBuilderCss from './workbench/modelBuilder/modelBuilder.css';
import {createProjectReferenceSource,createReferenceFeedback,openProjectReferences,restoreGisDraftReferences} from './projectReferences.mjs';
import assistantCss from './workbench/assistant.css';
import stacCss from './workbench/stac.css';
import pythonCss from './workbench/python-gis.css';
import {loadExtensionSnapshot,extensionEnabled} from './workbench/extensions.mjs';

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
    void update();const timer=setInterval(update,3000);window.addEventListener('focus',update);
    return ()=>{active=false;controller.abort();clearInterval(timer);window.removeEventListener('focus',update);dispose?.();feedback.clear();};
  },'geospace: project references');
  ctx.effect(() => { const style = document.createElement('style'); style.dataset.geospace = 'true'; style.textContent = mapCss + globeCss + css + layoutCss + floatingCss + assistantCss + modelBuilderCss + stacCss + pythonCss; document.head.appendChild(style); return () => { abort.abort(); style.remove(); }; });
  function Panel({SessionProvider,renderSlot}:any) {return <Workbench renderAssistant={project=><GisAssistant ctx={ctx} project={project} SessionProvider={SessionProvider} renderSlot={renderSlot} signal={abort.signal} onReference={(id:string,actions:any)=>openProjectReferences(ctx,id,actions)} subscribeReferenceError={feedback.subscribe} restoreDraftReferences={restoreDraftReferences}/>}/>;}
  function Icon({ size }: any) { return <span style={{ fontSize: size || 16, fontWeight: 700 }}>◎</span>; }
  registerAssistantSlots(ctx,Panel,ScopedGisConversation,Icon);
}
