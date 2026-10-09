import React, { useCallback, useEffect, useRef, useState } from 'react';
import type { Content, Layer, Project, Task, Tool } from './api';
import { api, download, toolName, toolDescription } from './api';
import { MapPane } from './MapPane';
import { ToolDialog } from './ToolDialog';
import { QgisCatalog } from './QgisCatalog';
import { FileImportDialog } from './FileImportDialog';
import { DrawingPanel } from './DrawingPanel';
import { MapPreview } from './MapPreview';
import { QgisRunDialog } from './QgisRunDialog';
import { DatabaseDialog } from './DatabaseDialog';

const states: Record<string, string> = { queued: '排队中', running: '计算中', cancelling: '正在取消', cancelled: '已取消', succeeded: '已完成', failed: '失败' };
export function Workbench({ onAsk }: { onAsk: (project: Project, text: string) => Promise<void> }) {
  const [projects, setProjects] = useState<Project[]>([]), [project, setProject] = useState<Project | null>(null), [tools, setTools] = useState<Tool[]>([]);
  const [contents, setContents] = useState<Record<string, Content>>({}), [tasks, setTasks] = useState<Task[]>([]), [selected, setSelected] = useState(''), [fit, setFit] = useState<string | null>(null);
  const [windows, setWindows] = useState<string[]>([]), [search, setSearch] = useState(''), [toolbox, setToolbox] = useState(false), [table, setTable] = useState(false), [identify, setIdentify] = useState<Record<string, any> | null>(null);
  const [error, setError] = useState(''), [ready, setReady] = useState(false), [goal, setGoal] = useState(''), [asking, setAsking] = useState(false), [tab, setTab] = useState<'assistant' | 'style'>('assistant');
  const [databaseOpen,setDatabaseOpen]=useState(false),[databaseTaskId,setDatabaseTaskId]=useState<string|undefined>();
  const [qgisAlgorithm,setQgisAlgorithm] = useState<string | null>(null);
  const [mapPreview,setMapPreview] = useState<string | null>(null);
  const [drawingOpen,setDrawingOpen] = useState(false), [drawingDraft,setDrawingDraft] = useState<any>(null);
  const drawingHandler = useRef<((point: [number,number]) => void) | null>(null);
  const receiveDrawingPoint = useCallback((point: [number,number]) => { drawingHandler.current?.(point); },[]);
  const registerDrawing = useCallback((handler: ((point: [number,number]) => void) | null) => { drawingHandler.current=handler; },[]);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [qgisOpen, setQgisOpen] = useState(false), [preferred, setPreferred] = useState<Record<string, string>>({});
  const [styleDrafts, setStyleDrafts] = useState<Record<string, Layer['style']>>({});
  const draftStyles = useRef<Record<string, Layer['style']>>({});
  const styleTimers = useRef<Record<string, any>>({}), styleQueue = useRef<Promise<void>>(Promise.resolve());
  const upload = useRef<HTMLInputElement>(null), current = useRef<Project | null>(null), cache = useRef<Record<string, Content>>({}), versions = useRef<Record<string, string>>({}), loadToken = useRef(0), requested = useRef(''), pending = useRef<Record<string, { token: number; promise: Promise<void> }>>({}), viewTimer = useRef<any>(null);
  current.current = project;
  function failure(e: any) { setError(e?.message || 'GIS 服务暂时不可用'); }
  const refresh = useCallback(async (id: string) => {
    if (requested.current !== id) return;
    const token = loadToken.current;
    if (pending.current[id]?.token === token) return pending.current[id].promise;
    const operation = (async () => {
    try {
      const p: Project = await api('GET', '/v1/projects/' + id);
      const next: Record<string, Content> = {}; const nextVersions: Record<string, string> = {};
      for (const layer of p.layers) {
        nextVersions[layer.id] = layer.resource.version;
        next[layer.id] = cache.current[layer.id] && versions.current[layer.id] === layer.resource.version ? cache.current[layer.id] : await api('GET', '/v1/projects/' + id + '/layers/' + layer.id + '/content');
      }
      const t = await api('GET', '/v1/projects/' + id + '/tasks');
      if (token !== loadToken.current) return;
      current.current = p;
      setProject(old => old?.id === p.id && old.revision === p.revision ? old : p);
      const changed = Object.keys(next).length !== Object.keys(cache.current).length || Object.keys(next).some(k => next[k] !== cache.current[k]);
      cache.current = next; versions.current = nextVersions;
      if (changed) setContents(next);
      setTasks(t.tasks); setSelected(old => p.layers.some(l => l.id === old) ? old : p.layers[0]?.id || '');
      localStorage.setItem('geospace-project', p.id);
    } catch (e) { if (token === loadToken.current) failure(e); }
    })();
    pending.current[id] = { token, promise: operation };
    try { await operation; } finally { if (pending.current[id]?.promise === operation) delete pending.current[id]; }
  }, []);
  async function choose(id: string) {
    clearTimeout(viewTimer.current); Object.values(styleTimers.current).forEach(clearTimeout); styleTimers.current = {}; loadToken.current++; requested.current = id;
    cache.current = {}; versions.current = {}; draftStyles.current = {}; setStyleDrafts({}); current.current = null;
    setProject(null); setDatabaseOpen(false); setDatabaseTaskId(undefined); setQgisAlgorithm(null); setMapPreview(null); setDrawingOpen(false); setDrawingDraft(null); drawingHandler.current=null; setUploadFile(null); setQgisOpen(false); setWindows([]); setIdentify(null); setFit(null); setTasks([]); setContents({}); setError('');
    if (id) await refresh(id);
  }
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        await api('GET', '/health');
        const [p, t] = await Promise.all([api('GET', '/v1/projects'), api('GET', '/v1/tools')]);
        if (!active) return; setReady(true); setProjects(p.projects); setTools(t.tools);
        const saved = localStorage.getItem('geospace-project');
        const chosen = p.projects.find((v: Project) => v.id === saved) || p.projects[0];
        if (chosen) await choose(chosen.id);
      } catch (e) { if (active) failure(e); }
    })();
    return () => { active = false; loadToken.current++; clearTimeout(viewTimer.current); Object.values(styleTimers.current).forEach(clearTimeout); styleTimers.current = {}; };
  }, []);
  useEffect(() => {
    if (!project) return;
    const timer = setInterval(() => { if (requested.current === project.id) void refresh(project.id); }, 1500);
    return () => clearInterval(timer);
  }, [project?.id]);
  async function create() {
    const name = window.prompt('工程名称', '新建GIS工程'); if (!name?.trim()) return;
    try { const p = await api('POST', '/v1/projects', { name }); setProjects(v => [p, ...v]); await choose(p.id); }
    catch (e) { failure(e); }
  }
  async function addImported(result: any) {
    const p = current.current; if (!p) return;
    const saved = await api('POST', '/v1/projects/' + p.id + '/layers', { name: result.descriptor.name, resource: result.resource });
    await refresh(p.id);
    if (requested.current === p.id) { setSelected(saved.layers.at(-1).id); setFit(saved.layers.at(-1).id); }
  }
  async function patchLayer(layer: Layer, patch: any) {
    const p = current.current; if (!p) return;
    try { await api('PATCH', '/v1/projects/' + p.id + '/layers/' + layer.id, { revision: p.revision, ...patch }); await refresh(p.id); setError(''); }
    catch (e) { failure(e); await refresh(p.id); }
  }
  function editStyle(layer: Layer, patch: Partial<Layer['style']>) {
    const origin = current.current?.id; if (!origin) return;
    const style = { ...(draftStyles.current[layer.id] || layer.style), ...patch };
    draftStyles.current[layer.id] = style; setStyleDrafts({ ...draftStyles.current }); clearTimeout(styleTimers.current[layer.id]);
    styleTimers.current[layer.id] = setTimeout(() => {
      styleQueue.current = styleQueue.current.then(async () => {
        for (let attempt = 0; attempt < 2; attempt++) {
          const p = current.current;
          if (!p || p.id !== origin || requested.current !== origin || !p.layers.some(l => l.id === layer.id)) return;
          try {
            const saved = await api('PATCH', '/v1/projects/' + p.id + '/layers/' + layer.id, { revision: p.revision, style });
            if (requested.current === origin) {
              current.current = saved; setProject(saved);
              if (draftStyles.current[layer.id] === style) { delete draftStyles.current[layer.id]; setStyleDrafts({ ...draftStyles.current }); }
            }
            return;
          } catch (e) { if (attempt === 0) await refresh(origin); else failure(e); }
        }
      });
    }, 350);
  }
  async function remove(layer: Layer) {
    const p = current.current; if (!p) return;
    try { await api('DELETE', '/v1/projects/' + p.id + '/layers/' + layer.id + '?revision=' + p.revision); await refresh(p.id); }
    catch (e) { failure(e); }
  }
  async function reorder(layer: Layer, delta: number) {
    const p = current.current; if (!p) return;
    const order = p.layers.map(l => l.id), index = order.indexOf(layer.id), to = index + delta; if (to < 0 || to >= order.length) return;
    [order[index], order[to]] = [order[to], order[index]];
    try { await api('PATCH', '/v1/projects/' + p.id, { revision: p.revision, layer_order: order }); await refresh(p.id); }
    catch (e) { failure(e); }
  }
  function saveView(center: [number, number], zoom: number) {
    const origin = current.current?.id;
    clearTimeout(viewTimer.current);
    viewTimer.current = setTimeout(async () => {
      const p = current.current; if (!p || p.id !== origin || requested.current !== origin) return;
      try { const saved = await api('PATCH', '/v1/projects/' + p.id, { revision: p.revision, view: { ...p.view, center, zoom } }); if (current.current?.id === p.id) { current.current = saved; setProject(saved); } }
      catch (e) { await refresh(p.id); }
    }, 500);
  }
  function locate(id: string) { setFit(null); requestAnimationFrame(() => setFit(id)); }
  async function ask() {
    if (!project || !goal.trim()) return;
    setAsking(true); setError('');
    try { await onAsk(project, goal.trim()); }
    catch (e) { failure(e); }
    finally { setAsking(false); }
  }
  const active = project?.layers.find(l => l.id === selected), content = contents[selected];
  const displayStyle = active ? styleDrafts[active.id] || active.style : undefined;
  const rows = content?.geojson?.features || [], columns: string[] = [...new Set<string>(rows.flatMap((f: any) => Object.keys(f.properties || {})))];
  return <main className="gs-workbench">
    <header className="gs-top"><div className="gs-brand"><strong>GS</strong><span>GEOSPACE <small>GIS WORKSPACE</small></span></div><nav><button onClick={create}>新建工程</button><button onClick={() => upload.current?.click()} disabled={!project}>添加数据</button><button onClick={() => {setDatabaseTaskId(undefined);setDatabaseOpen(true);}} disabled={!project}>数据库</button><button onClick={() => setToolbox(v => !v)} disabled={!project}>分析工具</button><button onClick={() => { const id = content?.kind === 'raster' ? 'map.raster' : 'map.thematic'; setWindows(v => v.includes(id) ? v : [...v,id]); }} disabled={!active}>制作地图</button><button onClick={() => setDrawingOpen(true)} disabled={!project}>绘制要素</button><button onClick={() => setTable(v => !v)} disabled={!active}>属性表</button><button onClick={() => setQgisOpen(v => !v)} disabled={!project}>QGIS工具库</button><button onClick={() => active && download('/v1/projects/' + project!.id + '/layers/' + active.id + '/content', active.name + '.json').catch(failure)} disabled={!active}>导出图层</button></nav><span className={'gs-connection ' + (ready ? 'online' : '')}>{ready ? 'GIS 服务在线' : '等待 GIS 服务'}</span></header>
    <div className="gs-projectbar"><select aria-label="选择GIS工程" value={project?.id || ''} onChange={e => { void choose(e.target.value); }}><option value="">选择工程</option>{projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select><span>{project ? project.layers.length + ' 个图层 · 自动保存工程' : '创建工程，然后添加空间数据'}</span></div>
    {error && <div className="gs-banner" role="alert"><span>{error}</span><button onClick={() => setError('')}>×</button></div>}
    <div className="gs-body">
      <aside className="gs-layers"><h2>图层</h2>{!project?.layers.length && <p className="gs-empty">添加矢量或栅格数据，选择工具开始分析。</p>}{project?.layers.map((layer, index) => <div className={'gs-layer ' + (selected === layer.id ? 'selected' : '')} key={layer.id}>
        <div><input aria-label={layer.name + '可见性'} type="checkbox" checked={layer.visible} onChange={e => void patchLayer(layer, { visible: e.target.checked })} /><button className="gs-layername" onClick={() => setSelected(layer.id)}>{layer.name}</button><span className="gs-swatch" style={{ background: layer.style.color }} /></div>
        {selected === layer.id && <div className="gs-layer-actions"><button onClick={() => locate(layer.id)}>定位</button><button onClick={() => { setTab('style'); }}>样式</button><button onClick={() => setTable(true)}>属性</button><button onClick={() => void reorder(layer, -1)} disabled={!index}>↑</button><button onClick={() => void reorder(layer, 1)} disabled={index === project.layers.length - 1}>↓</button><button onClick={() => void remove(layer)}>移除</button></div>}
        <small>{contents[layer.id]?.kind === 'raster' ? '栅格' : '矢量'}{contents[layer.id]?.descriptor?.feature_count !== undefined ? ' · ' + contents[layer.id].descriptor.feature_count + ' 要素' : ''}</small>
      </div>)}<div className="gs-layer-footer"><button onClick={() => upload.current?.click()} disabled={!project}>＋ 添加数据</button></div></aside>
      <section className="gs-center">{project ? <MapPane project={project} contents={contents} fit={fit} onView={saveView} onIdentify={setIdentify} onError={setError} draft={drawingDraft} onDrawPoint={drawingOpen ? receiveDrawingPoint : undefined} /> : <div className="gs-start"><span>GEOSPACE / GIS</span><h1>从一个地图工程开始</h1><p>添加数据、选择分析工具，或用自然语言描述地理任务。</p><button className="gs-primary" onClick={create} disabled={!ready}>新建工程</button></div>}
        {identify && <div className="gs-identify"><header>位置 / 要素属性<button onClick={() => setIdentify(null)}>×</button></header>{Object.entries(identify).map(([k, v]) => <div key={k}><span>{k}</span><b>{typeof v === 'object' ? JSON.stringify(v) : String(v)}</b></div>)}</div>}
        {toolbox && <div className="gs-toolbox"><header>分析工具<button onClick={() => setToolbox(false)}>×</button></header><input aria-label="搜索GIS工具" placeholder="搜索名称或分析任务" value={search} onChange={e => setSearch(e.target.value)} /><p>{tools.length} 项已接入分析工具 · 更多算法见QGIS工具库</p><div>{tools.filter(t => (toolName(t) + toolDescription(t) + t.name + t.description + t.id).toLowerCase().includes(search.toLowerCase())).map(t => <button key={t.id} onClick={() => { if(t.id==='qgis.run')setQgisOpen(true);else if(t.id.startsWith('db.')){setDatabaseTaskId(undefined);setDatabaseOpen(true);}else setWindows(v => v.includes(t.id) ? v : [...v, t.id]); }}><strong>{toolName(t)}</strong><small>{toolDescription(t)}</small></button>)}</div></div>}
        {project && windows.map((id, index) => tools.find(t => t.id === id) ? <ToolDialog key={id} offset={index} initialLayerId={selected} defaultImplementation={preferred[id]} tool={tools.find(t => t.id === id)!} project={project} contents={contents} onClose={() => setWindows(v => v.filter(k => k !== id))} onAccepted={() => void refresh(project.id)} /> : null)}
        {drawingOpen && project && <DrawingPanel projectId={project.id} onClose={() => { setDrawingOpen(false); setDrawingDraft(null); drawingHandler.current=null; }} onRegisterHandler={registerDrawing} onPreview={setDrawingDraft} onSaved={async receipt => { await refresh(receipt.project_id); if (requested.current === receipt.project_id) { setSelected(receipt.layer_id); locate(receipt.layer_id); } }} />}
        {uploadFile && project && <FileImportDialog key={project.id + uploadFile.name} file={uploadFile} onClose={() => setUploadFile(null)} onImported={addImported} />}
        {qgisOpen && <QgisCatalog onRun={setQgisAlgorithm} onClose={() => setQgisOpen(false)} onBuffer={() => { setPreferred(v => ({ ...v, 'vector.buffer': 'qgis' })); setWindows(v => v.includes('vector.buffer') ? v : [...v, 'vector.buffer']); setQgisOpen(false); }} />}
      </section>
      <aside className="gs-right"><div className="gs-tabs"><button className={tab === 'assistant' ? 'active' : ''} onClick={() => setTab('assistant')}>GIS 助手</button><button className={tab === 'style' ? 'active' : ''} onClick={() => setTab('style')}>图层样式</button></div>
        {tab === 'assistant' ? <><p className="gs-muted">选择当前工程，描述需要完成的空间分析。助手使用 DSH 主模型，Jev 为可选辅助。</p><textarea aria-label="地理任务" value={goal} onChange={e => setGoal(e.target.value)} placeholder="例如：对学校建立 1 千米缓冲区，并统计周边设施" /><button className="gs-primary" disabled={!project || !goal.trim() || asking} onClick={ask}>{asking ? '正在连接助手…' : '交给 GIS 助手'}</button><h2>任务记录</h2>{!tasks.length && <p className="gs-empty">分析任务与成果将保存在当前工程。</p>}{tasks.map(t => <article className="gs-task" key={t.id}><div><strong>{t.request.output_name || (tools.find(x => x.id === t.request.tool_id) ? toolName(tools.find(x => x.id === t.request.tool_id)!) : '') || 'GIS 分析'}</strong><span className={'gs-state ' + t.status}>{states[t.status] || t.status}</span></div>{t.error && <p className="gs-error">{t.error}</p>}<footer>{t.output_layer_id && <button onClick={() => { setSelected(t.output_layer_id!); locate(t.output_layer_id!); }}>查看结果</button>}{t.artifact_id && t.request.tool_id.startsWith('db.') && <button onClick={()=>{setDatabaseTaskId(t.id);setDatabaseOpen(true);}}>查看表格</button>}{t.artifact_id && ['map.thematic','map.raster'].includes(t.request.tool_id) && <button onClick={() => setMapPreview(t.artifact_id!)}>查看地图</button>}{t.artifact_id && <button onClick={() => download('/v1/artifacts/' + t.artifact_id, (t.request.output_name || 'GIS成果') + '.json').catch(failure)}>下载成果</button>}{['queued', 'running'].includes(t.status) && <button onClick={async () => { try { await api('POST', '/v1/projects/' + project!.id + '/tasks/' + t.id + '/cancel'); await refresh(project!.id); } catch (e) { failure(e); } }}>取消任务</button>}</footer></article>)}</> : active ? <div className="gs-style"><h2>{active.name}</h2><label>填充色<input type="color" value={displayStyle!.color} onChange={e => editStyle(active, { color: e.target.value })} /></label><label>边界色<input type="color" value={displayStyle!.outline} onChange={e => editStyle(active, { outline: e.target.value })} /></label><label>透明度<input type="range" min="0" max="1" step="0.05" value={displayStyle!.opacity} onChange={e => editStyle(active, { opacity: Number(e.target.value) })} /></label><label>线宽<input type="number" min="0" max="20" value={displayStyle!.width} onChange={e => editStyle(active, { width: Number(e.target.value) })} /></label></div> : <p className="gs-empty">先选择一个图层。</p>}
      </aside>
    </div>
    {table && active && <section className="gs-table"><header>{active.name} · 属性表 <span>{rows.length} 个要素</span><button onClick={() => setTable(false)}>×</button></header>{content?.kind === 'raster' ? <p className="gs-muted">栅格没有矢量属性表，请使用波段统计工具。</p> : <div><table><thead><tr><th>序号</th>{columns.map(k => <th key={k}>{k}</th>)}</tr></thead><tbody>{rows.slice(0, 200).map((f: any, i: number) => <tr key={i}><td>{i + 1}</td>{columns.map(k => <td key={k}>{typeof f.properties?.[k] === 'object' ? JSON.stringify(f.properties[k]) : String(f.properties?.[k] ?? '')}</td>)}</tr>)}</tbody></table>{rows.length > 200 && <p className="gs-muted">当前显示前 200 行；完整属性保留在数据与导出中。</p>}</div>}</section>}
    <footer className="gs-status"><span>{active ? active.name : '未选择图层'}</span><span>{tasks.filter(t => ['queued', 'running', 'cancelling'].includes(t.status)).length} 项活动任务</span><span>坐标显示 WGS84 · 分析使用明确单位</span></footer>
    <input ref={upload} type="file" accept=".geojson,.json,.gpkg,.kml,.gml,.gpx,.fgb,.zip,.tif,.tiff,.img,.jp2,.dem,.asc" hidden onChange={e => { setUploadFile(e.target.files?.[0] || null); e.target.value = ''; }} />
  {databaseOpen && project && <DatabaseDialog key={project.id+String(databaseTaskId)} project={project} tasks={tasks} initialTaskId={databaseTaskId} onClose={()=>setDatabaseOpen(false)} onAccepted={()=>refresh(project.id)}/>}
  {mapPreview && <MapPreview artifactId={mapPreview} onClose={() => setMapPreview(null)} />}{qgisAlgorithm && project && <QgisRunDialog algorithmId={qgisAlgorithm} project={project} contents={contents} initialLayerId={selected} onClose={()=>setQgisAlgorithm(null)} onAccepted={()=>refresh(project.id)} />}</main>;
}
