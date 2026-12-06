import React, {createContext, useContext} from 'react';

const DockContext = createContext(false);
export function useDockedPanel() { return useContext(DockContext); }

export function Dock({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <div className={'gs-dock ' + className} data-docked>
    <DockContext.Provider value>{children}</DockContext.Provider>
  </div>;
}

export function WorkspaceMessage({ title, hint, children }: { title: string; hint?: string; children?: React.ReactNode }) {
  return <div className="gs-workspace-message"><div className="gs-workspace-message-card"><strong>{title}</strong>{hint&&<p>{hint}</p>}{children}</div></div>;
}

export function DataHubWorkspace({ sources, current, onSource, children }: {
  sources: {id: string; label: string; disabled?: boolean}[];
  current: string;
  onSource: (id: string) => void;
  children: React.ReactNode;
}) {
  return <div className="gs-data-workspace">
    <div role="group" aria-label="数据来源" className="gs-source-navigation">
      {sources.map(source => <button key={source.id} onClick={() => onSource(source.id)} aria-pressed={current === source.id} disabled={source.disabled} title={source.disabled?'此数据源需要在插件与引擎的扩展管理中启用':undefined}>{source.label}</button>)}
    </div>
    <Dock>{children}</Dock>
  </div>;
}
