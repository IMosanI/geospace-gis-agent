import React, { useEffect, useRef, useState } from 'react';
import type { Project } from './api.ts';

const workspaces = [
  ['map', '地图面板', 'M3 5 9 3l6 2 6-2v16l-6 2-6-2-6 2ZM9 3v16m6-14v16'],
  ['data', '空间数据库', 'M4 6c0-4 16-4 16 0s-16 4-16 0Zm0 0v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0'],
  ['imagery', '遥感影像', 'm2 8 10-5 10 5-10 5Zm1 5 9 5 9-5M3 17l9 5 9-5'],
  ['modeling', '地理建模', 'M3 3h6v6H3zm12 12h6v6h-6zM6 9v9h9m0-15h6v6h-6zm3 6v6'],
  ['cartography', '专题图制作', 'M4 3h16v18H4zm3 13 4-5 3 3 3-4m-9-3h2'],
  ['tasks', '任务与成果', 'M8 5H4v16h16V5h-4M8 3h8v4H8zm0 10 2 2 6-5m-8 8h8'],
  ['model-config', '模型配置', 'M14 11a5 5 0 1 0-4-4l-7 7v6h5v-3h3z'],
  ['extensions', '插件与引擎', 'M3 3h7v7H3zm11 0h7v7h-7zm0 11h7v7h-7zM3 14h7v7H3z'],
  ['settings', '工程与设置', 'M3 6h18M3 12h18M3 18h18M8 4v4m8 2v4m-9 2v4'],
] as const;

export type WorkspaceId = typeof workspaces[number][0];
export const workspaceTitle = (id: WorkspaceId) => workspaces.find(entry => entry[0] === id)?.[1] ?? '地图面板';

export function workspaceFromSearch(search: string, hasModelSettings: boolean): WorkspaceId {
  const params = new URLSearchParams(search);
  const id = params.get('workspace') || (params.get('panel') === 'model' ? 'modeling' : 'map');
  return workspaces.some(entry => entry[0] === id) && (id !== 'model-config' || hasModelSettings) ? id as WorkspaceId : 'map';
}

export function WorkspaceIcon({ path }: { path: string }) {
  return <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.55" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={path}/></svg>;
}

type Props = {
  host: 'web' | 'dsh';
  workspace: WorkspaceId;
  onNavigate: (id: WorkspaceId) => void;
  disabled: Partial<Record<WorkspaceId, string>>;
  hasModelSettings: boolean;
  projects: Project[];
  project: Project | null;
  onChoose: (id: string) => void;
  onCreate: () => void;
  onStatus: () => void;
  ready: boolean;
  connecting: boolean;
  activeTasks: number;
};

export function WorkbenchSidebar({ host, workspace, onNavigate, disabled, hasModelSettings, projects, project, onChoose, onCreate, onStatus, ready, connecting, activeTasks }: Props) {
  const storageKey = 'geospace-sidebar:' + host;
  const [preference, setPreference] = useState<boolean | null>(() => {
    try { const saved = localStorage.getItem(storageKey); return saved === null ? null : saved === 'expanded'; }
    catch { return null; }
  });
  const [drawer, setDrawer] = useState(false);
  const drawerButton = useRef<HTMLButtonElement>(null);
  const nav = useRef<HTMLElement>(null);
  const onlineLabel = ready ? 'GIS 服务在线' : connecting ? '正在连接 GIS 服务…' : 'GIS 服务未连接';
  function toggle() {
    const compact = nav.current?.getBoundingClientRect().width ? nav.current.getBoundingClientRect().width < 100 : host === 'dsh';
    setPreference(compact);
    try { localStorage.setItem(storageKey, compact ? 'expanded' : 'rail'); } catch {}
  }
  useEffect(() => {
    if (!drawer) return;
    nav.current?.querySelector<HTMLButtonElement>('[aria-current="page"]')?.focus();
    const dismiss = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      setDrawer(false);
      drawerButton.current?.focus();
    };
    document.addEventListener('keydown', dismiss);
    return () => document.removeEventListener('keydown', dismiss);
  }, [drawer]);
  function item(entry: typeof workspaces[number]) {
    const [id, label, icon] = entry;
    return <button key={id} type="button" className="gs-nav-item" title={disabled[id] || label} aria-label={label}
      aria-current={workspace === id ? 'page' : undefined} disabled={Boolean(disabled[id])}
      onClick={() => { onNavigate(id); setDrawer(false); if (drawer) drawerButton.current?.focus(); }}>
      <WorkspaceIcon path={icon}/><span>{label}</span>
      {id === 'tasks' && activeTasks > 0 && <b className="gs-nav-count" aria-label={`${activeTasks} 项活动任务`}>{activeTasks}</b>}
    </button>;
  }
  return <>
    <button ref={drawerButton} className="gs-mobile-navigation" type="button" aria-label="主功能导航" aria-expanded={drawer} onClick={() => setDrawer(!drawer)}><WorkspaceIcon path="M4 6h16M4 12h16M4 18h16"/></button>
    {drawer && <button tabIndex={-1} className="gs-nav-scrim" type="button" aria-label="关闭导航" onClick={() => { setDrawer(false); drawerButton.current?.focus(); }}/>}
    <nav ref={nav} aria-label="主功能导航" className="gs-sidebar" data-host={host} data-preference={preference === null ? 'auto' : preference ? 'expanded' : 'rail'} data-drawer={drawer}>
      <div className="gs-sidebar-brand"><button type="button" aria-label="切换侧栏宽度" title="展开或折叠侧栏" onClick={toggle}><WorkspaceIcon path="M3 4h18v16H3zM9 4v16m7-11-3 3 3 3"/></button><strong>GeoSpace</strong></div>
      <div className="gs-sidebar-project">
        <label title={project?.name || '选择工程'}><WorkspaceIcon path="M3 6h7l2 2h9v11H3Z"/><select aria-label="选择GIS工程" value={project?.id || ''} onChange={event => onChoose(event.target.value)}><option value="">选择工程</option>{projects.map(value => <option key={value.id} value={value.id}>{value.name}</option>)}</select></label>
        <button type="button" title="新建工程" aria-label="新建工程" onClick={onCreate} disabled={!ready}>＋</button>
      </div>
      <div className="gs-sidebar-links">
        <div className="gs-nav-group"><small>空间工作台</small>{workspaces.filter(([id])=>!['model-config','extensions','settings'].includes(id)).map(item)}</div>
        {hasModelSettings && <div className="gs-nav-group"><small>模型</small>{workspaces.filter(([id])=>id==='model-config').map(item)}</div>}
        <div className="gs-nav-group"><small>扩展</small>{workspaces.filter(([id])=>id==='extensions').map(item)}</div>
      </div>
      <div className="gs-sidebar-footer">
        {workspaces.filter(([id])=>id==='settings').map(item)}
        <button type="button" className="gs-nav-item gs-nav-service" aria-label={`${onlineLabel}，查看诊断`} title={onlineLabel} onClick={onStatus}><i data-state={ready ? 'online' : connecting ? 'pending' : 'offline'}/><span>{onlineLabel}</span></button>
      </div>
    </nav>
  </>;
}
