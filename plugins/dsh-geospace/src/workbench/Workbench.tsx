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
import { mapFilename } from './mapExport.mjs';
import { AttributeTable } from './AttributeTable';
import { WorkbenchMenu } from './WorkbenchMenu';

const states: Record<string, string> = { queued: '排队中', running: '计算中', cancelling: '正在取消', cancelled: '已取消', succeeded: '已完成', failed: '失败' };
export function Workbench({ onAsk }: { onAsk: (project: Project, text: string) => Promise<void> }) {
  const [projects, setProjects] = useState<Project[]>([]), [project, setProject] = useState<Project | null>(null), [tools, setTools] = useState<Tool[]>([]);
  const [contents, setContents] = useState<Record<string, Content>>({}), [tasks, setTasks] = useState<Task[]>([]), [selected, setSelected] = useState(''), [fit, setFit] = useState<string | null>(null);
  const [windows, setWindows] = useState<string[]>([]), [search, setSearch] = useState(''), [toolbox, setToolbox] = useState(false), [table, setTable] = useState(false), [identify, setIdentify] = useState<Record<string, any> | null>(null);
  const [error, setError] = useState(''), [ready, setReady] = useState(false), [goal, setGoal] = useState(''), [asking, setAsking] = useState(false), [tab, setTab] = useState<'assistant' | 'style'>('assistant');
  const [exporting,setExporting]=useState(false),mapExport=useRef<(()=>Promise<Blob>)|null>(null),exportEpoch=useRef(0),latestView=useRef<any>(null);
  const registerMapExport=useCallback((handler:(()=>Promise<Blob>)|null)=>{mapExport.current=handler;},[]);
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
    exportEpoch.current++;setExporting(false);latestView.current=null;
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
    latestView.current={projectId:origin,center,zoom};
    clearTimeout(viewTimer.current);
    viewTimer.current = setTimeout(async () => {
      const p = current.current; if (!p || p.id !== origin || requested.current !== origin) return;
      try { const saved = await api('PATCH', '/v1/projects/' + p.id, { revision: p.revision, view: { ...p.view, center, zoom } }); if (current.current?.id === p.id) { current.current = saved; setProject(saved); } }
      catch (e) { await refresh(p.id); }
    }, 500);
  }
  async function changeBasemap(basemap: 'osm'|'blank') {
    const p=current.current;if(!p)return;clearTimeout(viewTimer.current);
    const view=latestView.current?.projectId===p.id?{...p.view,center:latestView.current.center,zoom:latestView.current.zoom}:{...p.view};
    try{const saved=await api('PATCH','/v1/projects/'+p.id,{revision:p.revision,view:{...view,basemap}});if(requested.current===p.id){current.current=saved;setProject(saved);}}catch(e){if(requested.current===p.id){failure(e);await refresh(p.id);}}
  }
  async function exportCurrentMap() {
    const p=current.current,handler=mapExport.current;if(!p||!handler||exporting)return;
    const token=++exportEpoch.current;setExporting(true);setError('');
    try{const blob=await handler();if(token!==exportEpoch.current||requested.current!==p.id)return;const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=mapFilename(p.name);link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){if(token===exportEpoch.current&&requested.current===p.id)failure(e);}finally{if(token===exportEpoch.current)setExporting(false);}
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
  return <main className="gs-workbench">
    <header className="gs-top"><div className="gs-brand"><strong>GS</strong><span>GEOSPACE <small>GIS WORKSPACE</small></span></div><nav aria-label="GIS工作台菜单"><WorkbenchMenu label="工程"><button onClick={create}>新建工程</button></WorkbenchMenu><WorkbenchMenu label="数据"><button onClick={()=>upload.current?.click()} disabled={!project}>添加矢量 / 栅格文件</button><button onClick={()=>{setDatabaseTaskId(undefined);setDatabaseOpen(true);}} disabled={!project}>PostGIS 数据库</button><button onClick={()=>setDrawingOpen(true)} disabled={!project}>绘制点 / 线 / 面</button><hr/><button onClick={()=>active&&download('/v1/projects/'+project!.id+'/layers/'+active.id+'/content',active.name+'.json').catch(failure)} disabled={!active}>导出当前图层</button></WorkbenchMenu><WorkbenchMenu label="分析"><button onClick={()=>setToolbox(v=>!v)} disabled={!project}>常用分析工具</button><button onClick={()=>setQgisOpen(v=>!v)} disabled={!project}>QGIS 工具库</button><hr/><button onClick={()=>setTable(v=>!v)} disabled={!active}>查看属性表</button></WorkbenchMenu><WorkbenchMenu label="制图"><button onClick={()=>{const id=content?.kind==='raster'?'map.raster':'map.thematic';setWindows(v=>v.includes(id)?v:[...v,id]);}} disabled={!active}>制作专题地图</button><button onClick={exportCurrentMap} disabled={!project||exporting}>{exporting?'正在导出…':'导出当前视图 PNG'}</button></WorkbenchMenu></nav><span className={'gs-connection ' + (ready ? 'online' : '')}>{ready ? 'GIS 服务在线' : '等待 GIS 服务'}</span></header>
    <div className="gs-projectbar"><select aria-label="选择GIS工程" value={project?.id || ''} onChange={e => { void choose(e.target.value); }}><option value="">选择工程</option>{projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select>{project&&<label>底图 <select aria-label="选择底图" value={project.view.basemap} onChange={e=>changeBasemap(e.target.value as 'osm'|'blank')}><option value="osm">OpenStreetMap</option><option value="blank">空白底图</option></select></label>}<span>{project ? project.layers.length + ' 个图层 · 自动保存工程' : '创建工程，然后添加空间数据'}</span></div>
    {error && <div className="gs-banner" role="alert"><span>{error}</span><button onClick={() => setError('')}>×</button></div>}
    <div className="gs-body">
      <aside className="gs-layers"><h2>图层</h2>{!project?.layers.length && <p className="gs-empty">添加矢量或栅格数据，选择工具开始分析。</p>}{project?.layers.map((layer, index) => <div className={'gs-layer ' + (selected === layer.id ? 'selected' : '')} key={layer.id}>
        <div><input aria-label={layer.name + '可见性'} type="checkbox" checked={layer.visible} onChange={e => void patchLayer(layer, { visible: e.target.checked })} /><button className="gs-layername" onClick={() => setSelected(layer.id)}>{layer.name}</button><span className="gs-swatch" style={{ background: layer.style.color }} /></div>
        {selected === layer.id && <div className="gs-layer-actions"><button onClick={() => locate(layer.id)}>定位</button><button onClick={() => { setTab('style'); }}>样式</button><button onClick={() => setTable(true)}>属性</button><button onClick={() => void reorder(layer, -1)} disabled={!index}>↑</button><button onClick={() => void reorder(layer, 1)} disabled={index === project.layers.length - 1}>↓</button><button onClick={() => void remove(layer)}>移除</button></div>}
        <small>{contents[layer.id]?.kind === 'raster' ? '栅格' : '矢量'}{contents[layer.id]?.descriptor?.feature_count !== undefined ? ' · ' + contents[layer.id].descriptor.feature_count + ' 要素' : ''}</small>
      </div>)}<div className="gs-layer-footer"><button onClick={() => upload.current?.click()} disabled={!project}>＋ 添加数据</button></div></aside>
      <section className="gs-center">{project ? <MapPane project={project} contents={contents} fit={fit} onView={saveView} onIdentify={setIdentify} onError={setError} onRegisterExport={registerMapExport} draft={drawingDraft} onDrawPoint={drawingOpen ? receiveDrawingPoint : undefined} /> : <div className="gs-start"><span>GEOSPACE / GIS</span><h1>从一个地图工程开始</h1><p>添加数据、选择分析工具，或用自然语言描述地理任务。</p><button className="gs-primary" onClick={create} disabled={!ready}>新建工程</button></div>}
        {identify && <div className="gs-identify"><header>位置 / 要素属性<button onClick={() => setIdentify(null)}>×</button></header>{Object.entries(identify).map(([k, v]) => <div key={k}><span>{k}</span><b>{typeof v === 'object' ? JSON.stringify(v) : String(v)}</b></div>)}</div>}
        {toolbox && <div className="gs-toolbox"><header>分析工具<button onClick={() => setToolbox(false)}>×</button></header><input aria-label="搜索GIS工具" placeholder="搜索名称或分析任务" value={search} onChange={e => setSearch(e.target.value)} /><p>{tools.length} 项已接入分析工具 · 更多算法见QGIS工具库</p><div>{tools.filter(t => (toolName(t) + toolDescription(t) + t.name + t.description + t.id).toLowerCase().includes(search.toLowerCase())).map(t => <button key={t.id} onClick={() => { if(t.id==='qgis.run')setQgisOpen(true);else if(t.id.startsWith('db.')){setDatabaseTaskId(undefined);setDatabaseOpen(true);}else setWindows(v => v.includes(t.id) ? v : [...v, t.id]); }}><strong>{toolName(t)}</strong><small>{toolDescription(t)}</small></button>)}</div></div>}
        {project && windows.map((id, index) => tools.find(t => t.id === id) ? <ToolDialog key={id} offset={index} initialLayerId={selected} defaultImplementation={preferred[id]} tool={tools.find(t => t.id === id)!} project={project} contents={contents} onClose={() => setWindows(v => v.filter(k => k !== id))} onAccepted={() => void refresh(project.id)} /> : null)}
        {drawingOpen && project && <DrawingPanel projectId={project.id} onClose={() => { setDrawingOpen(false); setDrawingDraft(null); drawingHandler.current=null; }} onRegisterHandler={registerDrawing} onPreview={setDrawingDraft} onSaved={async receipt => { await refresh(receipt.project_id); if (requested.current === receipt.project_id) { setSelected(receipt.layer_id); locate(receipt.layer_id); } }} />}
        {uploadFile && project && <FileImportDialog key={project.id + uploadFile.name} file={uploadFile} onClose={() => setUploadFile(null)} onImported={addImported} />}
        {qgisOpen && <QgisCatalog onRun={setQgisAlgorithm} onClose={() => setQgisOpen(false)} onBuffer={() => { setPreferred(v => ({ ...v, 'vector.buffer': 'qgis' })); setWindows(v => v.includes('vector.buffer') ? v : [...v, 'vector.buffer']); setQgisOpen(false); }} />}
      </section>
      <aside className="gs-right"><div className="gs-tabs"><button className={tab === 'assistant' ? 'active' : ''} onClick={() => setTab('assistant')}>GIS 助手</button><button className={tab === 'style' ? 'active' : ''} onClick={() => setTab('style')}>图层样式</button></div>
        {tab === 'assistant' ? <><p className="gs-muted">描述分析目标、数据和范围；助手使用 DSH 默认主模型，成果保存在当前工程。</p><textarea aria-label="地理任务" value={goal} onChange={e => setGoal(e.target.value)} placeholder="例如：对学校建立 1 千米缓冲区，并统计周边设施" /><button className="gs-primary" disabled={!project || !goal.trim() || asking} onClick={ask}>{asking ? '正在连接助手…' : '交给 GIS 助手'}</button><h2>任务记录</h2>{!tasks.length && <p className="gs-empty">分析任务与成果将保存在当前工程。</p>}{tasks.map(t => <article className="gs-task" key={t.id}><div><strong>{t.request.output_name || (tools.find(x => x.id === t.request.tool_id) ? toolName(tools.find(x => x.id === t.request.tool_id)!) : '') || 'GIS 分析'}</strong><span className={'gs-state ' + t.status}>{states[t.status] || t.status}</span></div>{t.error && <p className="gs-error">{t.error}</p>}<footer>{t.output_layer_id && <button onClick={() => { setSelected(t.output_layer_id!); locate(t.output_layer_id!); }}>查看结果</button>}{t.artifact_id && t.request.tool_id.startsWith('db.') && <button onClick={()=>{setDatabaseTaskId(t.id);setDatabaseOpen(true);}}>查看表格</button>}{t.artifact_id && ['map.thematic','map.raster'].includes(t.request.tool_id) && <button onClick={() => setMapPreview(t.artifact_id!)}>查看地图</button>}{t.artifact_id && <button onClick={() => download('/v1/artifacts/' + t.artifact_id, (t.request.output_name || 'GIS成果') + '.json').catch(failure)}>下载成果</button>}{['queued', 'running'].includes(t.status) && <button onClick={async () => { try { await api('POST', '/v1/projects/' + project!.id + '/tasks/' + t.id + '/cancel'); await refresh(project!.id); } catch (e) { failure(e); } }}>取消任务</button>}</footer></article>)}</> : active ? <div className="gs-style"><h2>{active.name}</h2><label>填充色<input type="color" value={displayStyle!.color} onChange={e => editStyle(active, { color: e.target.value })} /></label><label>边界色<input type="color" value={displayStyle!.outline} onChange={e => editStyle(active, { outline: e.target.value })} /></label><label>透明度<input type="range" min="0" max="1" step="0.05" value={displayStyle!.opacity} onChange={e => editStyle(active, { opacity: Number(e.target.value) })} /></label><label>线宽<input type="number" min="0" max="20" value={displayStyle!.width} onChange={e => editStyle(active, { width: Number(e.target.value) })} /></label></div> : <p className="gs-empty">先选择一个图层。</p>}
      </aside>
    </div>
    {table && active && <AttributeTable key={active.id} name={active.name} geojson={content?.geojson} kind={content?.kind||'vector'} onClose={()=>setTable(false)}/>}
    <footer className="gs-status"><span>{active ? active.name : '未选择图层'}</span><span>{tasks.filter(t => ['queued', 'running', 'cancelling'].includes(t.status)).length} 项活动任务</span><span>坐标显示 WGS84 · 分析使用明确单位</span></footer>
    <input ref={upload} type="file" accept=".geojson,.json,.gpkg,.kml,.gml,.gpx,.fgb,.zip,.tif,.tiff,.img,.jp2,.dem,.asc" hidden onChange={e => { setUploadFile(e.target.files?.[0] || null); e.target.value = ''; }} />
  {databaseOpen && project && <DatabaseDialog key={project.id+String(databaseTaskId)} project={project} tasks={tasks} initialTaskId={databaseTaskId} onClose={()=>setDatabaseOpen(false)} onAccepted={()=>refresh(project.id)}/>}
  {mapPreview && <MapPreview artifactId={mapPreview} onClose={() => setMapPreview(null)} />}{qgisAlgorithm && project && <QgisRunDialog algorithmId={qgisAlgorithm} project={project} contents={contents} initialLayerId={selected} onClose={()=>setQgisAlgorithm(null)} onAccepted={()=>refresh(project.id)} />}</main>;
}
