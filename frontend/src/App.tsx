import { scientificSourcePatch } from "./modules/rasterDefinitions";
import { useCallback, useEffect, useRef, useState } from "react";
import { Database, Layers3, ScanSearch, SquareStack, Bot, GitBranch } from "lucide-react";
import { MapViewport, type MapHandle } from "./components/MapViewport";
import { MenuBar, PanelRail, DockPanel, StatusBar, type Menu } from "./components/WorkbenchShell";
import { BottomPanel, HelpPanel, InspectPanel, ResourcePanel } from "./components/Panels";
import { ContributedWindow, utilityContributions } from "./modules/windows";
import { webTools, webTool } from "./modules/webTools";
import { useSources } from "./hooks/useSources";
import { ToolWindow } from "./components/ToolWindow";
import { ToolForm, TOOL_TITLES } from "./components/ToolForms";
import { AssistantPanel } from "./components/AssistantPanel";
import { useGeoWorkspace } from "./hooks/useGeoWorkspace";
import { useToolWindows } from "./hooks/useToolWindows";
import { useToolSessions } from "./hooks/useToolSessions";
import { type ToolId, type SessionResult } from "./lib/toolSessions";
import type { Artifact, Position } from "./types";
import { mapArtifact } from "./types";
import "./tool-windows.css";

const leftItems = [
  {id: "browser", label: "浏览", icon: <Database size={16} />},
  {id: "layers", label: "图层", icon: <Layers3 size={16} />},
  {id: "results", label: "成果", icon: <SquareStack size={16} />},
];
const rightItems = [
  {id: "assistant", label: "助手", icon: <Bot size={16} />},
  {id: "workflow", label: "流程", icon: <GitBranch size={16} />},
  {id: "inspect", label: "检查", icon: <ScanSearch size={16} />},
];
export default function App() {
  const workspace = useGeoWorkspace();
  const map = useRef<MapHandle>(null), fileInput = useRef<HTMLInputElement>(null);
  const coordinate = useRef<HTMLSpanElement>(null), zoom = useRef<HTMLSpanElement>(null);
  const area = useRef<HTMLDivElement>(null);
  const [bounds, setBounds] = useState({width: window.innerWidth, height: window.innerHeight - 68});
  const windows = useToolWindows({width: bounds.width, height: Math.max(0, bounds.height - 44)});
  const windowsRef = useRef(windows); windowsRef.current = windows;
  const viewRevision = useRef(0), runViews = useRef<Partial<Record<ToolId, {view: number; revision: number}>>>({});
  const [history, setHistory] = useState<SessionResult[]>([]);
  const [selectedOrigin, setSelectedOrigin] = useState<{toolId: ToolId; revision: number; runId: string} | null>(null);
  const [width, setWidth] = useState(window.innerWidth);
  const [leftTab, setLeftTab] = useState<"browser" | "layers" | "results">("browser");
  const [rightTab, setRightTab] = useState<"assistant" | "inspect">("assistant");
  const [leftOpen, setLeftOpen] = useState(window.innerWidth > 800), [rightOpen, setRightOpen] = useState(false);
  const [leftWidth, setLeftWidth] = useState(264), [rightWidth, setRightWidth] = useState(312);
  const [bottomOpen, setBottomOpen] = useState(false), [bottomTab, setBottomTab] = useState<"properties" | "logs">("properties");
  const [showPoint, setShowPoint] = useState(true), [showBuffer, setShowBuffer] = useState(true), [showInput, setShowInput] = useState(true);
  const [pickingOwner, setPickingOwner] = useState<ToolId | null>(null);
  const pickingRef = useRef(pickingOwner); pickingRef.current = pickingOwner;
  const [help, setHelp] = useState<"project" | "usage" | "shortcuts" | "limits" | null>(null);
  const viewChange = useCallback(() => { viewRevision.current++; workspace.markViewChange(); }, [workspace.markViewChange]);
  const displayArtifact = useCallback((artifact: Artifact) => {
    setShowBuffer(true); setBottomTab("properties"); setBottomOpen(true);
    const data = mapArtifact(artifact); if (data) map.current?.fitResult(data);
    if(artifact.type==='RasterResult'){const [w,s,e,n]=artifact.raster.bounds;map.current?.fitResult({type:'Feature',properties:{},geometry:{type:'Polygon',coordinates:[[[w,s],[e,s],[e,n],[w,n],[w,s]]]}});}
  }, []);
  const sources = useSources({
    captureView: () => {
      const ticket = workspace.captureSnapshotView();
      return () => {
        const state = windowsRef.current.windows.find(item => item.id === "sources");
        return !!state?.open && !state.minimized && windowsRef.current.activeId === "sources" && ticket();
      };
    },
    onSnapshot: async (description, current) => {
      const shown = await workspace.acceptSnapshot(description, current);
      if (shown) { setSelectedOrigin(null); setShowInput(true); setBottomTab("properties"); setBottomOpen(true); }
      return shown;
    },
  });
  const sessions = useToolSessions({datasets: workspace.datasets, service: workspace.service, tools: workspace.tools, onLog: workspace.addLog,
    onComplete: (result, current) => {
      setHistory(previous => [result, ...previous.filter(item => item.run.id !== result.run.id)].slice(0, 40));
      const state = windowsRef.current.windows.find(item => item.id === result.toolId), ticket = runViews.current[result.toolId];
      if (current && state?.open && !state.minimized && windowsRef.current.activeId === result.toolId && ticket?.view === viewRevision.current && ticket.revision === result.revision) {
        workspace.publishResult(result.run, result.artifact);
        setSelectedOrigin({toolId: result.toolId, revision: result.revision, runId: result.run.id});
        displayArtifact(result.artifact);
      }
    },
  });
  useEffect(() => {
    if (!area.current) return;
    const observer = new ResizeObserver(entries => { const rect = entries[0].contentRect; setBounds({width: rect.width, height: rect.height}); setWidth(window.innerWidth); });
    observer.observe(area.current); return () => observer.disconnect();
  }, []);
  useEffect(() => { if (width <= 800) {setLeftOpen(false); setRightOpen(false);} }, [width]);
  const focusWindow = (id: string) => requestAnimationFrame(() => area.current?.querySelector<HTMLElement>("[data-tool-window-id=\"" + CSS.escape(id) + "\"]")?.focus());
  const openTool = (id: ToolId, preserveDecision = false) => {
    if (pickingRef.current === id) {setPickingOwner(null); pickingRef.current = null;}
    viewChange(); if (!preserveDecision) workspace.clearDecision();
    sessions.ensure(id, workspace.datasetId);
    if (id.startsWith("raster.") || id.startsWith("insar.")) {
      if (!sessions.sessions[id].draft.rasterId && workspace.decisionRasterId) {
        // Context only carries an ID. Require explicit scientific declarations until the source is selected in its form.
        sessions.patch(id, id.startsWith("insar.") ? scientificSourcePatch(workspace.decisionRasterId, undefined) : {rasterId: workspace.decisionRasterId});
      }
    }
    windows.open(id, TOOL_TITLES[id], {width: 700, height: 550}); focusWindow(id);
  };
  const openUtility = (id: "workflow" | "toolbox" | "sources" | "resources" | "planner") => {
    viewChange(); workspace.clearDecision();
    const contribution = utilityContributions[id];
    windows.open(id, contribution.title, contribution.size); focusWindow(id);
  };
  const restoreWindow = (id: string) => { if (pickingRef.current === id) {setPickingOwner(null); pickingRef.current = null;} viewChange(); workspace.clearDecision(); windows.restore(id); focusWindow(id); };
  const closeWindow = (id: string) => { if (id === "sources") sources.invalidate(); viewChange(); workspace.clearDecision(); if (pickingRef.current === id) {setPickingOwner(null); pickingRef.current = null;} windows.close(id); };
  const cancelPicking = () => {
    const owner = pickingRef.current; if (!owner) return;
    viewChange(); workspace.clearDecision(); setPickingOwner(null); pickingRef.current = null; windows.restore(owner); focusWindow(owner);
  };
  const startPicking = () => {
    if (pickingRef.current) cancelPicking();
    openTool("vector.buffer"); workspace.clearDecision();
    pickingRef.current = "vector.buffer"; setPickingOwner("vector.buffer"); windows.minimize("vector.buffer");
  };
  const selectPoint = useCallback((point: Position) => {
    const owner = pickingRef.current; if (!owner) return;
    viewChange(); workspace.clearDecision(); sessions.pickPoint(owner, point); workspace.selectPoint(point);
    setShowPoint(true); setPickingOwner(null); pickingRef.current = null; windows.restore(owner); focusWindow(owner);
  }, [viewChange, workspace.clearDecision, workspace.selectPoint, sessions.pickPoint, windows.restore]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (document.querySelector(".menu-popup")) return;
      if (help) {event.preventDefault(); setHelp(null); return;}
      if (pickingRef.current) {event.preventDefault(); cancelPicking(); return;}
      const focused = (document.activeElement as HTMLElement | null)?.closest<HTMLElement>("[data-tool-window-id]");
      const id = focused?.dataset.toolWindowId;
      if (id) {event.preventDefault(); closeWindow(id);}
    };
    window.addEventListener("keydown", onKey); return () => window.removeEventListener("keydown", onKey);
  });
  useEffect(() => { if (workspace.inputData) {setShowInput(true); map.current?.fitResult(workspace.inputData);} }, [workspace.inputData]);
  const point = sessions.sessions["vector.buffer"].draft.point;
  const shownWorkspace = {...workspace, point};
  const metrics = useCallback((point: Position | null, currentZoom: number) => {
    if (coordinate.current) coordinate.current.textContent = point ? point[1].toFixed(5) + ", " + point[0].toFixed(5) : "—";
    if (zoom.current) zoom.current.textContent = currentZoom.toFixed(1);
  }, []);
  const ensureLeft = (tab: typeof leftTab) => {setLeftTab(tab); setLeftOpen(true); if (width <= 1100) setRightOpen(false);};
  const openLeft = (tab: typeof leftTab) => {viewChange(); if (leftOpen && leftTab === tab) setLeftOpen(false); else ensureLeft(tab);};
  const openRight = (tab: typeof rightTab) => {viewChange(); if (rightOpen && rightTab === tab) setRightOpen(false); else {setRightTab(tab); setRightOpen(true); if (width <= 1100) setLeftOpen(false);}};
  const focusResult = () => {viewChange(); if(workspace.artifact)displayArtifact(workspace.artifact);};
  const focusInput = () => {viewChange(); if (workspace.inputData) map.current?.fitResult(workspace.inputData);};
  const openInput = () => {viewChange(); workspace.setAttributeView("input"); setBottomTab("properties"); setBottomOpen(true);};
  const showResult = () => {viewChange(); if (workspace.artifact) {workspace.setAttributeView("result"); setBottomTab("properties"); setBottomOpen(true);}};
  const viewSessionResult = (result: SessionResult) => {viewChange(); workspace.clearDecision(); workspace.publishResult(result.run, result.artifact); setSelectedOrigin({toolId: result.toolId, revision: result.revision, runId: result.run.id}); displayArtifact(result.artifact);};
  const runTool = (id: ToolId) => {viewChange(); workspace.clearDecision(); runViews.current[id] = {view: viewRevision.current, revision: sessions.sessions[id].revision}; void sessions.execute(id);};
  const workflowResult = (artifact: Artifact) => {setSelectedOrigin(null); displayArtifact(artifact);};
  const reset = () => {viewChange(); workspace.reset(); sources.reset(); sessions.reset(); windows.reset(); setHistory([]); setSelectedOrigin(null); setPickingOwner(null); pickingRef.current = null; setBottomOpen(false); map.current?.resetView();};
  const draftChanged = selectedOrigin && workspace.run?.id === selectedOrigin.runId && sessions.sessions[selectedOrigin.toolId].revision !== selectedOrigin.revision;
  const menus: Menu[] = [
    {label: "项目", items: [
      {label: "在线数据源", action: () => openUtility("sources")},
      {label:"遥感与栅格资源",action:()=>openUtility("resources")},
      {label: "导入 GeoJSON", action: () => fileInput.current?.click()},
      {label: "加载合成样例", action: () => {ensureLeft("browser"); void workspace.loadSample();}},
      {label: "数据目录", action: () => ensureLeft("browser")},
      {label: "重置工作区 / 清除本页草稿", action: reset, danger: true},
      {label: "当前项目说明", action: () => setHelp("project")},
    ]},
    {label: "编辑", items: [
      {label: "缓冲区 / 在地图上选点", action: startPicking},
      {label: "取消地图选点", action: cancelPicking, disabled: !pickingOwner, reason: "未在选点"},
      {label: "清除缓冲中心点", action: () => {sessions.patch("vector.buffer", {point: null}); workspace.clearDecision();}, disabled: !point, reason: "尚未选点"},
      {label: "清除当前查看成果", action: () => {workspace.clearArtifact(); setSelectedOrigin(null);}, disabled: !workspace.artifact, reason: "暂无成果"},
    ]},
    {label: "视图", items: [
      {label: "浏览器面板", action: () => openLeft("browser")}, {label: "图层面板", action: () => openLeft("layers")},
      {label: "Jev 助手", action: () => openRight("assistant")}, {label: "成果检查", action: () => openRight("inspect")},
      {label: "成果与运行历史", action: () => ensureLeft("results")}, {label: "四步流程窗口", action: () => openUtility("workflow")},
      {label: "底部记录", action: () => {setBottomTab("logs"); setBottomOpen(true);}},
      {label: "重置地图视野", action: () => map.current?.resetView()},
      {label: "展开地图", action: () => {setLeftOpen(false); setRightOpen(false); setBottomOpen(false);}},
    ]},
    {label: "处理", items: [
      ...webTools.map(tool => ({label: tool.title, action: () => openTool(tool.id), disabled: !workspace.tools.some(registered => registered.id === tool.id), reason: "服务未注册"})),
      {label: "注册工具箱 / 搜索", action: () => openUtility("toolbox")},
      {label:"自然语言流程规划",action:()=>openUtility("planner")},
      {label: "四步流程模板与历史", action: () => openUtility("workflow")},
      {label: "Jev 工具识别", action: () => {setRightTab("assistant"); setRightOpen(true);}},
    ]},
    {label: "窗口", items: windows.windows.length ? windows.windows.map(state => ({label: state.title + (state.minimized ? " / 已最小化" : !state.open ? " / 已关闭" : " / 已打开"), action: () => restoreWindow(state.id)})) : [{label: "打开注册工具箱", action: () => openUtility("toolbox")}]},
    {label: "导出", items: [
      {label: workspace.artifact?.type === 'RasterResult' ? '当前栅格 / GeoTIFF' : workspace.artifact?.type === 'MapLayout' ? '当前专题图 / SVG' : workspace.artifact?.type === 'DatasetSummary' ? '当前摘要 / JSON' : '当前成果 / 完整 GeoJSON', action: workspace.download, disabled: !workspace.artifact, reason: "暂无成果"},
      {label: "源数据 / 完整 GeoJSON", action: workspace.downloadInput, disabled: !workspace.inputData, reason: "未加载数据"},
    ]},
    {label: "帮助", items: [
      {label: "操作说明", action: () => setHelp("usage")}, {label: "快捷键", action: () => setHelp("shortcuts")}, {label: "能力边界", action: () => setHelp("limits")},
    ]},
  ];
  return <div className="app-shell" onChangeCapture={() => {viewChange(); if (workspace.decisionBusy) workspace.clearDecision();}} onPointerDownCapture={event => {viewChange(); if (workspace.decisionBusy || (event.target as HTMLElement).closest(".tool-window-heading")) workspace.clearDecision();}} onKeyDownCapture={event => {if (["Enter", " "].includes(event.key)) viewChange(); if (workspace.decisionBusy && ["Tab", "Enter", " ", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) workspace.clearDecision();}}>
    <input ref={fileInput} type="file" accept=".geojson,.json,application/geo+json,application/json" hidden aria-label="导入 GeoJSON 文件" onChange={event => {const file = event.target.files?.[0]; event.target.value = ""; if (file) {viewChange(); ensureLeft("browser"); void workspace.uploadFile(file);}}} />
    <header className="topbar"><div className="brand">GEOSPACE<span className="brand-slash">/</span></div><MenuBar menus={menus} /><div className="topbar-end"><span>空间分析工作区</span></div></header>
    <div ref={area} className="workspace">
      <PanelRail side="left" items={leftItems} active={leftOpen ? leftTab : null} onSelect={id => openLeft(id as typeof leftTab)} />
      {leftOpen && <DockPanel side="left" title={{browser: "浏览器", layers: "图层", results: "成果与历史"}[leftTab]} width={leftWidth} onResize={setLeftWidth} onClose={() => setLeftOpen(false)}>
        <ResourcePanel mode={leftTab} workspace={shownWorkspace} showPoint={showPoint} showBuffer={showBuffer} showInput={showInput} setShowInput={setShowInput} onImportFile={() => fileInput.current?.click()} onOnlineSources={() => openUtility("sources")} onFocusInput={focusInput} onOpenInput={openInput} setShowPoint={setShowPoint} setShowBuffer={setShowBuffer} onSelectMode={startPicking} onFocusPoint={() => point && map.current?.focusPoint(point)} onFocusResult={focusResult} onOpenResults={showResult} />
        {leftTab === "results" && <div className="panel-stack execution-history"><div className="section-label">本页运行历史 <span>{history.length}</span></div><p className="muted">后台、已关闭窗口和旧草稿完成的成果均保留。查看成果显式切换地图与属性。</p>{history.map(result => <div className="history-entry" key={result.run.id}><strong>{TOOL_TITLES[result.toolId]} · {result.artifact.type === "FeatureCollection" ? result.artifact.features.length + " 条" : result.artifact.type}</strong><code>{result.run.id}</code><small>提交草稿 #{result.revision} / {sessions.sessions[result.toolId].revision === result.revision ? "当前输入" : "旧输入"}</small><button className="wide-button secondary" onClick={() => viewSessionResult(result)}>查看成果</button></div>)}</div>}
      </DockPanel>}
      <div className="center-column"><main className="map-region">
        <MapViewport ref={map} point={point} raster={workspace.artifact?.type==='RasterResult'?workspace.artifact:null} artifact={mapArtifact(workspace.artifact)} inputData={workspace.inputData} showInput={showInput} showPoint={showPoint} showBuffer={showBuffer} onSelect={selectPoint} onMetrics={metrics} onUserNavigate={() => {viewChange(); workspace.clearDecision();}} picking={!!pickingOwner} />
        <div className="map-hint">{pickingOwner ? "缓冲区选点 / 点击地图 · Esc 取消" : workspace.artifact ? "当前查看：" + workspace.run?.tool_id + (draftChanged ? " / 上次运行成果 · 输入已修改" : " / 已保存成果") : workspace.dataset ? workspace.dataset.name + " / " + workspace.dataset.feature_count + " 条 · 蓝色源数据" : "从项目菜单导入数据，或打开缓冲区后选点"}</div>
        {pickingOwner && <div className="picking-banner" role="status"><span>为缓冲区选择中心点</span><button onClick={cancelPicking}>取消 / 恢复窗口</button></div>}
      </main>{bottomOpen && <BottomPanel tab={bottomTab} setTab={setBottomTab} workspace={shownWorkspace} onClose={() => setBottomOpen(false)} onFocus={focusResult} onFocusInput={focusInput} />}</div>
      {rightOpen && <DockPanel side="right" title={rightTab === "assistant" ? "Jev 助手" : "成果检查"} width={rightWidth} onResize={setRightWidth} onClose={() => setRightOpen(false)}>{rightTab === "assistant" ? <AssistantPanel workspace={workspace} onChosen={id => webTool(id) && openTool(id, true)} /> : <InspectPanel artifact={workspace.artifact} run={workspace.run} />}</DockPanel>}
      <PanelRail side="right" items={rightItems} active={rightOpen ? rightTab : null} onSelect={id => id === "workflow" ? openUtility("workflow") : openRight(id as typeof rightTab)} />
      <div className="tool-window-layer" style={{bottom: 44}}>
        {windows.windows.filter(state => state.open && !state.minimized).map(state => <ToolWindow key={state.id} state={state} onActivate={() => {if (windows.activeId !== state.id) {viewChange(); workspace.clearDecision();} windows.activate(state.id);}} onClose={() => closeWindow(state.id)} onMinimize={() => {if (state.id === "sources") sources.invalidate(); viewChange(); workspace.clearDecision(); windows.minimize(state.id);}} onMaximize={() => {viewChange(); workspace.clearDecision(); windows.toggleMaximize(state.id);}} onMove={(x, y) => windows.move(state.id, x, y)} onResize={(width, height) => windows.resize(state.id, width, height)}>
          <ContributedWindow id={state.id} planner={{service:workspace.service,datasets:workspace.datasets,captureView:()=>{const ticket=workspace.captureSnapshotView();return()=>{const state=windowsRef.current.windows.find(item=>item.id==='planner');return !!state?.open&&!state.minimized&&windowsRef.current.activeId==='planner'&&ticket()}},onResult:(run,artifact)=>{viewChange();workspace.publishResult(run,artifact);setSelectedOrigin(null);displayArtifact(artifact)},onSaved:()=>void workspace.refreshWorkflows()}} resources={{onCatalog:()=>void workspace.refreshCatalog(),service:workspace.service,captureView:()=>{const ticket=workspace.captureSnapshotView();return()=>{const state=windowsRef.current.windows.find(item=>item.id==='resources');return !!state?.open&&!state.minimized&&windowsRef.current.activeId==='resources'&&ticket()}},onResult:(run,artifact)=>{viewChange();workspace.publishResult(run,artifact);setSelectedOrigin(null);displayArtifact(artifact)},onContext:workspace.setDecisionRasterId}} sources={{controller: sources, service: workspace.service}} workflow={{workspace, onRun: () => {viewChange(); setSelectedOrigin(null); void workspace.executeWorkflow(workflowResult);}, onResult: workflowResult}} toolbox={{tools: workspace.tools, onOpen: openTool}} renderTool={() => <ToolForm toolId={state.id as ToolId} session={sessions.sessions[state.id as ToolId]} datasets={workspace.datasets} service={workspace.service} registered={workspace.tools.some(tool => tool.id === state.id)} onPatch={patch => {viewChange(); workspace.clearDecision(); sessions.patch(state.id as ToolId, patch);}} onPick={startPicking} onRun={() => runTool(state.id as ToolId)} onView={() => {const session = sessions.sessions[state.id as ToolId]; if (session.run && session.artifact) viewSessionResult({toolId: state.id as ToolId, run: session.run, artifact: session.artifact, revision: session.resultRevision!});}} />} />
        </ToolWindow>)}
      </div>
      {!!windows.windows.filter(state => state.open && state.minimized).length && <nav className="window-tray" aria-label="已最小化工具窗口">{windows.windows.filter(state => state.open && state.minimized).map(state => <button key={state.id} onClick={() => restoreWindow(state.id)}>{state.title} ↑{!!webTool(state.id) && sessions.sessions[state.id as ToolId].busy ? " / 运行中" : ""}</button>)}</nav>}
    </div>
    <StatusBar coordinateRef={coordinate} zoomRef={zoom} selection={workspace.dataset?.name || (point ? "缓冲中心点" : "—")} service={workspace.service} onReconnect={() => void workspace.refreshService()} />
    {help && <HelpPanel section={help} onClose={() => setHelp(null)} />}
  </div>;
}
