import React from 'react';
import { Workbench } from './workbench/Workbench';
import type { Project } from './workbench/api';
import mapCss from 'ol/ol.css';
import globeCss from 'maplibre-gl/dist/maplibre-gl.css';
import floatingCss from './workbench/floatingWindow.css';
import layoutCss from './workbench/layout.css';
import css from './workbench/styles.css';
import { submitGisPrompt } from './session.mjs';

export const inject = ['slots', 'sessions', 'conversation', 'uiWorkspace', 'uiSession'];
export function apply(ctx: any) {
  const abort = new AbortController();
  ctx.effect(() => { const style = document.createElement('style'); style.dataset.geospace = 'true'; style.textContent = mapCss + globeCss + css + layoutCss + floatingCss; document.head.appendChild(style); return () => { abort.abort(); style.remove(); }; });
  async function ask(project: Project, text: string) {
    const workspaceReply = await fetch('/api/geospace/context', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ project_id: project.id }), signal: abort.signal });
    const workspace = await workspaceReply.json();
    if (!workspaceReply.ok) throw new Error(workspace.error || '无法建立GIS工程上下文');
    const key = 'geospace-session-' + project.id;
    await submitGisPrompt(ctx, {
      savedId: localStorage.getItem(key), cwd: workspace.cwd, text, signal: abort.signal,
      remember: (id: string) => localStorage.setItem(key, id),
      bind: async (id: string) => {
        const response = await fetch('/api/geospace/context', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ project_id: project.id, session_id: id }), signal: abort.signal });
        const result = await response.json(); if (!response.ok) throw new Error(result.error || 'GIS会话绑定失败');
      },
    });
  }
  function Panel() { return <Workbench onAsk={ask} />; }
  function Icon({ size }: any) { return <span style={{ fontSize: size || 16, fontWeight: 700 }}>◎</span>; }
  ctx.slots.inject('main', () => ctx.slots.register({ name: 'main', key: 'geospace' }, Panel));
  ctx.slots.inject('sidebar.panellist', () => ctx.slots.register({ name: 'sidebar.panellist', id: 'geospace', order: 30, label: () => 'GIS 工作台' }, Icon));
}
