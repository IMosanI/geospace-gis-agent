import React, {useEffect, useId, useRef, useState} from 'react';
import {MapLinkPanel} from './MapLinkPanel';
import type {MapLinkPort} from '@geospace/gis-core/workbench';
import {createSessionMonitor, readDesktopSessions} from './desktop-sessions.mjs';

type Layer = {
  name: string; kind: string; crs?: string|null;
  selected_count?: number|null; feature_count?: number|null;
  fields?: {name:string, type:string}[];
};
type Session = {
  session_id: string; host: string; host_version: string; active_layer?: Layer|null;
  view?: {crs:string, extent:number[]}|null; updated_at: string;
  binding_state?: 'unbound'|'matched'|'stale';
};
type State = {phase:'loading'|'ready'|'paused'|'error'; sessions: Session[]; busy:boolean; error?:string|null;};
const INITIAL: State = {phase:'loading', sessions:[], busy:false};
const countText = (n:number|null|undefined) => Number.isInteger(n) && n! >= 0 ? n!.toLocaleString('zh-CN') : '未提供';

function SessionCard({session}:{session:Session}) {
  const layer = session.active_layer;
  const at = new Date(session.updated_at);
  const host = session.host === 'qgis' ? 'QGIS' : session.host === 'arcgis-pro' ? 'ArcGIS Pro' : '桌面 GIS';
  const binding = session.binding_state;
  return <li className="desk-session-card">
    <div className="desk-session-host"><strong>{host}</strong><small>版本 {session.host_version || '未提供'}</small>
      <time dateTime={session.updated_at} title={Number.isNaN(at.getTime()) ? undefined : at.toLocaleString('zh-CN')}>上报 {Number.isNaN(at.getTime()) ? '时间未知' : at.toLocaleTimeString('zh-CN',{hour12:false})}</time>
    </div>
    {layer ? <>
      <p className="desk-layer-name">{layer.name || '未命名图层'} <small>{({vector:'矢量',raster:'栅格',other:'其他'} as Record<string,string>)[layer.kind] || '其他'}</small></p>
      <dl className="desk-grid">
        <div><dt>图层坐标系</dt><dd>{layer.crs || '未提供'}</dd></div>
        {layer.kind === 'vector' && <div><dt>选中 / 总要素</dt><dd>{countText(layer.selected_count)} / {countText(layer.feature_count)}</dd></div>}
      </dl>
      {!!layer.fields?.length && <details><summary>已共享字段（{layer.fields.length}）</summary>
        <ul className="desk-fields">{layer.fields.map((field, i)=><li key={i}>{field.name}<small>{field.type}</small></li>)}</ul>
      </details>}
    </> : <p className="desk-layer-name">无活动图层</p>}
    {session.view && <details><summary>桌面地图范围（{session.view.crs}）</summary>
      <p className="desk-extent">X 最小、Y 最小、X 最大、Y 最大：{session.view.extent.map(v => Number.isFinite(v) ? Number(v.toPrecision(9)).toString() : '未知').join('，')}</p>
    </details>}
    <p className={'desk-binding desk-' + (binding === 'stale' ? 'warn' : 'info')}>
      {binding === 'matched' ? '已匹配工程资源版本；不代表桌面编辑或选择集与快照一致。'
        : binding === 'stale' ? '工程资源版本已变化；重新核对并发送快照后再分析。'
        : '仅共享元数据，未匹配可分析的工程快照。'}
    </p>
  </li>;
}

export function DesktopSessions({project,mapLink}:{project:{id:string;name:string};mapLink?:MapLinkPort|null}) {
  const [opened,setOpened]=useState(false),[mapRole,setMapRole]=useState('off');
  const [state,setState] = useState<State>(INITIAL);
  const monitor = useRef<ReturnType<typeof createSessionMonitor> | null>(null);
  const dialog = useRef<HTMLDialogElement>(null), opener = useRef<HTMLButtonElement>(null);
  const title = useId(), desc = useId(), dialogId = useId();
  useEffect(() => {
    setState(INITIAL);
    const controller = createSessionMonitor({
      read:(signal:AbortSignal) => readDesktopSessions(project.id, signal),
      notify:(patch:Partial<State>) => setState(previous => ({...previous,...patch})),
      active:() => document.visibilityState === 'visible' && document.hasFocus()
    });
    monitor.current = controller;
    const changed = () => controller.visibility();
    document.addEventListener('visibilitychange', changed);
    window.addEventListener('focus', changed);
    window.addEventListener('blur', changed);
    changed();
    return () => {
      document.removeEventListener('visibilitychange', changed);
      window.removeEventListener('focus', changed);
      window.removeEventListener('blur', changed);
      controller.dispose();
      monitor.current = null;
    };
  },[project.id]);
  const n = state.sessions.length;
  const live = state.phase === 'ready' && n > 0;
  const summary = state.phase === 'error' ? '状态未知' : state.phase === 'paused' ? '已暂停刷新'
    : state.phase === 'loading' ? '正在检查' : live ? n + ' 个活跃会话' : '未共享';
  function open() {
    dialog.current?.showModal();setOpened(true);
    monitor.current?.refresh();
  }
  return <>
    <button type="button" ref={opener} className="desk-status-toggle" data-state={live?'live':state.phase}
      aria-label={'桌面联动：'+summary+(mapRole==='follow'?'，跟随中':mapRole==='drive'?'，广播中':'')} title={'桌面联动：'+summary}
      aria-haspopup="dialog" aria-controls={dialogId} onClick={open}>
      <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="2.5" y="3.5" width="19" height="13" rx="2"/><path d="M12 17v3m-4 0h8M6 12.5h3l2-4 2.5 5 1.5-2.5H18"/></svg>
      <span className="desk-status-text">{mapRole==='follow'?'跟随中':mapRole==='drive'?'广播中':'桌面联动'}</span>
      {live && <span className="desk-count">{n}</span>}
      {state.phase === 'error' && <span aria-hidden="true">?</span>}
    </button>
    <dialog id={dialogId} ref={dialog} aria-labelledby={title} aria-describedby={desc} className="desk-status-dialog"
      onClose={()=>{setOpened(false);opener.current?.focus();}}>
      <div className="desk-dialog-head"><div><span className="desk-kicker">本机桌面连接</span><h2 id={title}>桌面联动状态</h2></div>
        <button type="button" aria-label="关闭桌面联动状态" onClick={()=>dialog.current?.close()}>关闭</button></div>
      <p id={desc} className="desk-project">当前工程：<strong>{project.name}</strong></p>
      {mapLink?<MapLinkPanel key={mapLink.key} projectId={project.id} port={mapLink} opened={opened} onRole={setMapRole}/>:mapLink===null?<p className="desk-note">地图联动仅在未进行编辑的二维地图工作区可用。</p>:null}
      <div className="desk-status-tools"><span role="status">{summary}</span>
        <button type="button" disabled={state.busy} onClick={()=>monitor.current?.refresh()}>{state.busy?'读取中…':'刷新状态'}</button></div>
      {live ? <ul className="desk-session-list">{state.sessions.map(s=><SessionCard key={s.session_id} session={s}/>)}</ul>
        : <p className="desk-status-empty">{state.phase==='ready' ? '请在 QGIS 或 ArcGIS Pro 连接同一工程，并启用桌面上下文共享。' : state.phase==='error' ? state.error : state.phase==='paused' ? '窗口未激活，已暂停读取；返回后重新确认连接。' : '正在检查工程中的桌面会话…'}</p>}
      <p className="desk-note">桌面会话列表只读，不会移动地图。要分析桌面数据，请先发送快照。</p>
    </dialog>
  </>;
}
