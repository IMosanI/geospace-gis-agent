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
import assistantCss from './workbench/assistant.css';

export const inject = ['slots', 'sessions', 'conversation', 'uiWorkspace', 'uiSession', 'uiConversation'];
export function apply(ctx: any) {
  const abort = new AbortController();
  ctx.effect(() => { const style = document.createElement('style'); style.dataset.geospace = 'true'; style.textContent = mapCss + globeCss + css + layoutCss + floatingCss + assistantCss + modelBuilderCss; document.head.appendChild(style); return () => { abort.abort(); style.remove(); }; });
  function Panel({SessionProvider,renderSlot}:any) {return <Workbench renderAssistant={project=><GisAssistant ctx={ctx} project={project} SessionProvider={SessionProvider} renderSlot={renderSlot} signal={abort.signal}/>}/>;}
  function Icon({ size }: any) { return <span style={{ fontSize: size || 16, fontWeight: 700 }}>◎</span>; }
  registerAssistantSlots(ctx,Panel,ScopedGisConversation,Icon);
}
