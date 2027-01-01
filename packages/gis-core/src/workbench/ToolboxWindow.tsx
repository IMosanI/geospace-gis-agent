import {useDockedPanel} from './WorkspaceViews';
import React, {useEffect, useRef, useState} from 'react';
import {useFloatingWindow} from './useFloatingWindow';
import {toolName,api} from './api';
import type {Tool} from './api';
import {catalogKey,createToolCatalog,filterToolCatalog} from './toolCatalog.mjs';
import {ToolCatalogTree} from './ToolCatalogTree';

export function ToolboxWindow({tools, search, onSearch, onRun, onClose, hideHeader = false}: {tools: Tool[]; search: string; onSearch: (value: string) => void; onRun: (tool: Tool) => void; onClose: () => void; hideHeader?: boolean}) {
 const docked=useDockedPanel();
  const element = useRef<HTMLDivElement>(null), header = useFloatingWindow(element), searchInput = useRef<HTMLInputElement>(null);
  useEffect(() => {searchInput.current?.focus();}, []);
  const [matches, setMatches] = useState<string[] | null>(null), [busy, setBusy] = useState(false), [error, setError] = useState('');
  useEffect(() => {
    const abort = new AbortController(); let active = true;
    setMatches(null); setError('');
    if (!search.trim()) { setBusy(false); return () => { active = false; abort.abort(); }; }
    setBusy(true);
    const timer = setTimeout(async () => {
      try {
        const result = await api('POST', '/v1/tools/search', {query: search, limit: 100}, abort.signal);
        if (active) setMatches(result.tools.map((tool: Tool) => tool.id));
      } catch (e) { if (active) setError('服务检索暂不可用，显示本地名称匹配。'); }
      finally { if (active) setBusy(false); }
    }, 180);
    return () => { active = false; clearTimeout(timer); abort.abort(); };
  }, [search]);
  const [recent,setRecent]=useState<string[]>(()=>{
    try{return JSON.parse(localStorage.getItem('gs-recent-tools')||'[]');}catch{return [];}
  });
  function choose(t:Tool){
    const key=catalogKey(t),next=[key,...recent.filter(k=>k!==key)].slice(0,6);
    setRecent(next);localStorage.setItem('gs-recent-tools',JSON.stringify(next));onRun(t);
  }
  const entries=createToolCatalog(tools),visible=filterToolCatalog(entries,search,matches||[]);
  return <div ref={element} className="gs-toolbox" role={docked?'region':'dialog'} data-workspace-panel={docked||undefined} aria-label="空间分析工具箱">
    {!hideHeader&&<header {...header}><span>空间分析工具箱</span><button onClick={onClose} aria-label={docked?'收起分析工具箱':'关闭分析工具'}>×</button></header>}
    <input ref={searchInput} type="search" aria-label="搜索GIS工具" placeholder="搜索工具、工具集或任务，如邻近分析、坡度、NDWI" maxLength={500} value={search} onChange={e=>onSearch(e.target.value)}/>
    <p className="gs-catalog-count">{search.trim()?visible.length+' 个匹配工具':entries.length+' 个工具'} · 按工具箱与工具集浏览</p>
    {busy&&<p role="status">正在检索工具…</p>}{error&&<p role="status">{error}</p>}
    {!search.trim()&&recent.length>0&&<div className="gs-tool-favorites">最近使用 {recent.map(k=>entries.find((t:Tool)=>catalogKey(t)===k)).filter(Boolean).map(t=><button key={catalogKey(t)} onClick={()=>choose(t)}>{toolName(t)}</button>)}</div>}
    <ToolCatalogTree entries={visible} searching={Boolean(search.trim())} onRun={choose}/>
    {!busy&&!visible.length&&<p className="gs-empty">未找到匹配工具，请换用工具名称或分类名称。</p>}
  </div>;
}
