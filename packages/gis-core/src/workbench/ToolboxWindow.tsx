import React, {useEffect, useRef, useState} from 'react';
import {useFloatingWindow} from './useFloatingWindow';
import {api, toolName, toolDescription} from './api';
import type {Tool} from './api';
import {supportsBrowser} from '../processing/contract.mjs';

export function ToolboxWindow({tools, search, onSearch, onRun, onClose}: {tools: Tool[]; search: string; onSearch: (value: string) => void; onRun: (tool: Tool) => void; onClose: () => void}) {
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
  const localQuery = search.trim().normalize('NFKC').toLowerCase();
  const visible = matches === null ? tools.filter(tool => !localQuery || [toolName(tool), toolDescription(tool), tool.name, tool.description, tool.id, ...Object.values(tool.localizations || {}).flatMap(locale => locale.aliases)].join(' ').normalize('NFKC').toLowerCase().includes(localQuery)) : matches.map(id => tools.find(tool => tool.id === id)).filter((tool): tool is Tool => Boolean(tool));
  return <div ref={element} className="gs-toolbox"><header {...header}>分析工具<button onClick={onClose} aria-label="关闭分析工具">×</button></header><input ref={searchInput} type="search" aria-label="搜索GIS工具" placeholder="搜索名称或分析任务，如缓冲、坡度、遥感" maxLength={500} value={search} onChange={e => onSearch(e.target.value)}/><p>{visible.length} 项匹配 / {tools.length} 项已接入 · {tools.filter(supportsBrowser).length} 项可在浏览器计算 · 更多算法见 QGIS 工具库</p>{busy && <p role="status">正在检索工具…</p>}{error && <p role="status">{error}</p>}<div>{visible.map(tool => <button key={tool.id} onClick={() => onRun(tool)}><strong>{toolName(tool)}</strong><small>{toolDescription(tool)}</small>{supportsBrowser(tool)&&<small>可在浏览器计算 · 无需 QGIS</small>}</button>)}{!busy && !visible.length && <p className="gs-empty">未找到匹配工具，请换用分析名称或打开 QGIS 工具库。</p>}</div></div>;
}
