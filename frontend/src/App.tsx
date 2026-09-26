import { useCallback, useEffect, useRef, useState } from "react";
import * as maplibregl from "maplibre-gl";
import maplibreWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import type { Map as MapLibreMap } from "maplibre-gl";
import type * as GeoJSON from "geojson";
import {
  Activity, ArrowDownToLine, ChevronDown, CircleHelp, Compass, Database,
  Layers3, MapPin, Menu, MousePointer2, PanelLeftClose, PanelRightClose,
  Play, RotateCcw, Search, Settings2, Sparkles, SquareStack, Moon, Sun, X
} from "lucide-react";

type Position = [number, number];
type Feature = GeoJSON.Feature<GeoJSON.Polygon>;
type Tool = { id: string; name: string; description?: string };
type Run = { id: string; status: string; tool_id: string; artifact_id: string | null; error: string | null };
type ToolDecision = { choice: string; confidence: number; probabilities: Record<string, number>; model: string; decision_scope: string };
type Tab = "layers" | "data" | "results";
const initialPoint: Position = [114.1694, 22.3193];
const baseUrl = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
maplibregl.setWorkerUrl(maplibreWorkerUrl);

async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(baseUrl + path, init);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail || body);
    } catch { /* Keep HTTP status text. */ }
    throw new Error(response.status + " " + detail);
  }
  return response.json() as Promise<T>;
}

function formatCoordinate(value: number, positive: string, negative: string) {
  return Math.abs(value).toFixed(5) + "° " + (value >= 0 ? positive : negative);
}

export default function App() {
  const mapContainer = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const taskRevision = useRef(0);
  const decisionRevision = useRef(0);
  const mapDataRef = useRef<{ point: Position | null; artifact: Feature | null; showPoint: boolean; showBuffer: boolean }>({
    point: null, artifact: null, showPoint: true, showBuffer: true
  });
  const [point, setPoint] = useState<Position | null>(null);
  const [distance, setDistance] = useState("1");
  const [unit, setUnit] = useState<"km" | "m">("km");
  const [prompt, setPrompt] = useState("");
  const [jevConfigured, setJevConfigured] = useState(false);
  const [decision, setDecision] = useState<ToolDecision | null>(null);
  const [decisionBusy, setDecisionBusy] = useState(false);
  const [decisionError, setDecisionError] = useState("");
  const [tools, setTools] = useState<Tool[]>([]);
  const [service, setService] = useState<"checking" | "online" | "offline">("checking");
  const [run, setRun] = useState<Run | null>(null);
  const [artifact, setArtifact] = useState<Feature | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("layers");
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [resultOpen, setResultOpen] = useState(false);
  const [mobilePanel, setMobilePanel] = useState<"none" | "layers" | "task">("none");
  const [showPoint, setShowPoint] = useState(true);
  const [showBuffer, setShowBuffer] = useState(true);
  const [cursor, setCursor] = useState<Position | null>(null);
  const [zoom, setZoom] = useState(10.5);
  const [theme, setTheme] = useState<"dark" | "light">(() => localStorage.getItem("geospace-theme") === "light" ? "light" : "dark");
  useEffect(() => { localStorage.setItem("geospace-theme", theme); }, [theme]);

  const syncMap = useCallback((selected: Position | null, shape: Feature | null, pointVisible: boolean, bufferVisible: boolean) => {
    const map = mapRef.current;
    if (!map) return;
    const pointSource = map.getSource("selected-point") as maplibregl.GeoJSONSource | undefined;
    const bufferSource = map.getSource("buffer-result") as maplibregl.GeoJSONSource | undefined;
    pointSource?.setData(selected && pointVisible ? {
      type: "FeatureCollection",
      features: [{ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: selected } }]
    } : { type: "FeatureCollection", features: [] });
    bufferSource?.setData(shape && bufferVisible ? shape : { type: "FeatureCollection", features: [] });
  }, []);


  useEffect(() => {
    if (!mapContainer.current) return;
    const map = new maplibregl.Map({
      container: mapContainer.current,
      center: initialPoint,
      zoom: 10.5,
      minZoom: 2,
      attributionControl: false,
      style: {
        version: 8,
        sources: {
          osm: {
            type: "raster",
            tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
            tileSize: 256,
            attribution: "© OpenStreetMap contributors"
          }
        },
        layers: [{ id: "osm-base", type: "raster", source: "osm" }]
      }
    });
    mapRef.current = map;
    map.addControl(new maplibregl.NavigationControl({ showCompass: true }), "top-right");
    map.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-right");
    map.on("load", () => {
      const empty = { type: "FeatureCollection" as const, features: [] };
      map.addSource("buffer-result", { type: "geojson", data: empty });
      map.addLayer({ id: "buffer-fill", type: "fill", source: "buffer-result", paint: { "fill-color": "#22b8a2", "fill-opacity": 0.3 } });
      map.addLayer({ id: "buffer-outline", type: "line", source: "buffer-result", paint: { "line-color": "#008a79", "line-width": 3 } });
      map.addSource("selected-point", { type: "geojson", data: empty });
      map.addLayer({ id: "point-halo", type: "circle", source: "selected-point", paint: { "circle-radius": 12, "circle-color": "#008a79", "circle-opacity": 0.2 } });
      map.addLayer({ id: "point-core", type: "circle", source: "selected-point", paint: { "circle-radius": 5, "circle-color": "#ffffff", "circle-stroke-color": "#006f68", "circle-stroke-width": 3 } });
      const current = mapDataRef.current;
      syncMap(current.point, current.artifact, current.showPoint, current.showBuffer);
    });
    map.on("click", event => selectPoint([event.lngLat.lng, event.lngLat.lat]));
    map.on("mousemove", event => setCursor([event.lngLat.lng, event.lngLat.lat]));
    map.on("zoom", () => setZoom(map.getZoom()));
    return () => { map.remove(); mapRef.current = null; };
  }, [syncMap]);
  useEffect(() => {
    mapDataRef.current = { point, artifact, showPoint, showBuffer };
    syncMap(point, artifact, showPoint, showBuffer);
  }, [point, artifact, showPoint, showBuffer, syncMap]);
  useEffect(() => { const id = window.setTimeout(() => mapRef.current?.resize(), 230); return () => window.clearTimeout(id); }, [leftOpen, rightOpen, mobilePanel, resultOpen]);

  const refreshService = useCallback(async () => {
    setService("checking");
    try {
      await getJson<unknown>("/health");
      const result = await getJson<{ tools: Tool[] }>("/v1/tools");
      setTools(result.tools || []);
      const modelStatus = await getJson<{ configured: boolean }>("/v1/decisions/status").catch(() => null);
      setJevConfigured(modelStatus?.configured ?? false);
      setService("online");
    } catch {
      setService("offline");
      setTools([]);
      setJevConfigured(false);
    }
  }, []);
  useEffect(() => { void refreshService(); }, [refreshService]);

  const identifyTask = async () => {
    if (!prompt.trim()) { setDecisionError("请先输入要识别的地理任务。"); return; }
    setDecisionBusy(true);
    const revision = ++decisionRevision.current;
    setDecision(null);
    setDecisionError("");
    try {
      const result = await getJson<ToolDecision>("/v1/decisions/tool", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal: prompt.trim() })
      });
      if (decisionRevision.current === revision) setDecision(result);
    } catch (cause) {
      if (decisionRevision.current === revision) setDecisionError(cause instanceof Error ? cause.message : "Jev 暂不可用，请稍后重试。");
    } finally {
      setDecisionBusy(false);
    }
  };

  const clearPreviousResult = () => {
    taskRevision.current += 1;
    setArtifact(null);
    setRun(null);
    setResultOpen(false);
    setError("");
  };

  const selectPoint = (selected: Position | null) => {
    setPoint(selected);
    clearPreviousResult();
  };

  const execute = async () => {
    if (!point) { setError("请先在地图上选择一个分析中心点。"); return; }
    const numericDistance = Number(distance);
    if (!Number.isFinite(numericDistance) || numericDistance <= 0) { setError("请输入大于 0 的缓冲距离。"); return; }
    if (service !== "online") { setError("服务尚未连接。请启动后端并重试连接。"); return; }
    if (!tools.some(tool => tool.id === "vector.buffer")) { setError("当前服务未提供缓冲区工具。"); return; }
    setBusy(true);
    const revision = ++taskRevision.current;
    setError("");
    setArtifact(null);
    setRun(null);
    try {
      const created = await getJson<Run>("/v1/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tool_id: "vector.buffer",
          input: { geometry: { type: "Point", coordinates: point }, distance: numericDistance, unit },
          prompt: prompt.trim() || undefined,
          context: { client: "web", crs: "EPSG:4326" }
        })
      });
      if (taskRevision.current !== revision) return;
      setRun(created);
      let completed = created;
      if (created.status !== "succeeded" && created.status !== "failed") {
        for (let attempt = 0; attempt < 30; attempt++) {
          await new Promise(resolve => window.setTimeout(resolve, 800));
          completed = await getJson<Run>("/v1/runs/" + created.id);
          if (taskRevision.current !== revision) return;
          setRun(completed);
          if (completed.status === "succeeded" || completed.status === "failed") break;
        }
      }
      if (completed.status !== "succeeded" || !completed.artifact_id) {
        throw new Error(completed.error || "任务尚未完成，请稍后在任务记录中查看。");
      }
      const result = await getJson<Feature>("/v1/artifacts/" + completed.artifact_id);
      if (taskRevision.current !== revision) return;
      if (result.type !== "Feature" || result.geometry?.type !== "Polygon") throw new Error("服务返回的成果不是有效的面要素。");
      setArtifact(result);
      setShowBuffer(true);
      setResultOpen(true);
      setTab("results");
      setMobilePanel("none");
      const bounds = new maplibregl.LngLatBounds();
      for (const ring of result.geometry.coordinates) for (const coordinate of ring) bounds.extend([coordinate[0], coordinate[1]]);
      if (!bounds.isEmpty()) mapRef.current?.fitBounds(bounds, { padding: 85, maxZoom: 13, duration: 850 });
    } catch (cause) { if (taskRevision.current === revision) setError(cause instanceof Error ? cause.message : "分析失败，请重试。"); }
    finally { setBusy(false); }
  };

  const download = () => {
    if (!artifact) return;
    const blob = new Blob([JSON.stringify(artifact, null, 2)], { type: "application/geo+json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "buffer-" + (run?.id || "result") + ".geojson";
    anchor.click();
    URL.revokeObjectURL(url);
  };

  const reset = () => {
    selectPoint(null);
    mapRef.current?.flyTo({ center: initialPoint, zoom: 10.5 });
  };

  const distanceMetres = artifact?.properties?.distance_m;
  return (
    <div className={"app-shell theme-" + theme}>
      <header className="topbar">
        <button className="mobile-menu icon-button" aria-label="打开图层面板" onClick={() => setMobilePanel(mobilePanel === "layers" ? "none" : "layers")}><Menu size={20} /></button>
        <div className="brand"><span className="brand-symbol"><Compass size={19} strokeWidth={2.1} /></span><span>Geo<span className="brand-accent">Space</span></span><span className="brand-tag">GIS AGENT</span></div>
        <div className="header-divider" />
        <div className="workspace-name"><span className="workspace-dot" /> 空间分析工作台 <ChevronDown size={14} /></div>
        <nav className="workbench-nav" aria-label="工作台导航"><button onClick={() => { setTab("data"); setLeftOpen(true); }}>数据</button><button onClick={() => { setTab("layers"); setLeftOpen(true); }}>图层</button><button onClick={() => setRightOpen(true)}>分析</button><button onClick={() => { setTab("results"); setLeftOpen(true); }}>成果</button></nav>
        <div className="topbar-actions">
          <button className="icon-button theme-toggle" aria-label="切换明暗主题" title={theme === "dark" ? "切换浅色主题" : "切换深色主题"} onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>{theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}</button>
          <div className={"connection " + service}><span className="connection-light" />{service === "online" ? "服务已连接" : service === "checking" ? "正在连接" : "服务未连接"}</div>
          <button className="help-button icon-button" title="重新连接服务" onClick={() => void refreshService()}><RotateCcw size={17} /></button>
          <button className="mobile-task-button" onClick={() => setMobilePanel(mobilePanel === "task" ? "none" : "task")}><Sparkles size={16} /> 新建任务</button>
        </div>
      </header>

      <div className="workspace">
        <aside className={"sidebar left-sidebar " + (!leftOpen ? "collapsed " : "") + (mobilePanel === "layers" ? "mobile-visible" : "")}>
          <div className="panel-heading"><div><span className="eyebrow">WORKSPACE</span><h2>资源管理</h2></div><button className="icon-button desktop-only" title="收起侧栏" onClick={() => setLeftOpen(false)}><PanelLeftClose size={18} /></button><button className="icon-button mobile-only" aria-label="关闭面板" onClick={() => setMobilePanel("none")}><X size={18} /></button></div>
          <div className="side-tabs" role="tablist">
            <button className={tab === "layers" ? "active" : ""} onClick={() => setTab("layers")}><Layers3 size={15} /> 图层</button>
            <button className={tab === "data" ? "active" : ""} onClick={() => setTab("data")}><Database size={15} /> 数据</button>
            <button className={tab === "results" ? "active" : ""} onClick={() => setTab("results")}><SquareStack size={15} /> 成果</button>
          </div>
          {tab === "layers" && <div className="side-content">
            <div className="section-title">当前地图 <span>{(point ? 1 : 0) + (artifact ? 1 : 0)} 个图层</span></div>
            {artifact && <label className="layer-row"><input type="checkbox" checked={showBuffer} onChange={event => setShowBuffer(event.target.checked)} /><span className="layer-swatch buffer-swatch" /><span className="layer-text"><strong>缓冲区结果</strong><small>GeoJSON · 分析成果</small></span></label>}
            {point && <label className="layer-row"><input type="checkbox" checked={showPoint} onChange={event => setShowPoint(event.target.checked)} /><span className="layer-swatch point-swatch" /><span className="layer-text"><strong>分析中心点</strong><small>地图选择 · 点要素</small></span></label>}
            {!point && !artifact && <div className="empty-state"><div className="empty-icon"><MousePointer2 size={22} /></div><strong>从地图开始</strong><p>点击地图选择位置，分析内容会显示在这里。</p></div>}
            <div className="layer-footnote"><CircleHelp size={14} /> 点击地图可重新选择分析中心点</div>
          </div>}
          {tab === "data" && <div className="side-content">
            <div className="section-title">已配置的底图</div>
            <div className="data-card"><span className="data-card-icon"><Layers3 size={18} /></span><div><strong>OpenStreetMap 底图</strong><small>在线瓦片 · 参考地图</small></div><span className="data-live" /></div>
            <div className="small-note">当前里程碑支持地图选点与缓冲区分析。后续将接入多源空间数据目录。</div>
          </div>}
          {tab === "results" && <div className="side-content">
            <div className="section-title">本次会话的成果</div>
            {artifact ? <button className="result-list-item" onClick={() => { setResultOpen(true); setMobilePanel("none"); }}><span className="result-list-icon"><SquareStack size={17} /></span><span><strong>缓冲区分析</strong><small>任务 {run?.id.slice(0, 8)}</small></span><span className="result-arrow">↗</span></button> : <div className="empty-state compact"><div className="empty-icon"><SquareStack size={21} /></div><strong>暂无成果</strong><p>运行分析后，成果会显示在这里。</p></div>}
          </div>}
          <div className="sidebar-bottom"><span><span className="base-layer-dot" /> OSM Standard</span><span>EPSG:3857</span></div>
        </aside>

        <main className="map-area">
          <div ref={mapContainer} className="map-canvas" aria-label="可交互地图，点击选择缓冲区中心" />
          {!leftOpen && <button className="reopen-panel reopen-left icon-button desktop-only" title="打开资源面板" onClick={() => setLeftOpen(true)}><Layers3 size={19} /></button>}
          <div className="map-top-overlay"><span className="map-chip"><MapPin size={14} /> {point ? "已选分析位置" : "点击地图选择分析位置"}</span></div>
          <div className="map-quicktools"><button title="返回初始视野" onClick={() => mapRef.current?.flyTo({ center: initialPoint, zoom: 10.5 })}><Compass size={18} /></button><button title="清除当前分析" onClick={reset}><RotateCcw size={17} /></button></div>
          <div className="map-status"><span>{cursor ? formatCoordinate(cursor[1], "N", "S") + "  " + formatCoordinate(cursor[0], "E", "W") : "移动鼠标查看坐标"}</span><span>缩放 {zoom.toFixed(1)}</span></div>
          {resultOpen && artifact && <section className="result-drawer">
            <div className="drawer-header"><div><span className="eyebrow">ANALYSIS RESULT</span><h3>缓冲区分析结果</h3></div><div className="drawer-actions"><button className="secondary-button" onClick={download}><ArrowDownToLine size={15} /> 下载 GeoJSON</button><button className="icon-button" title="收起结果" onClick={() => setResultOpen(false)}><X size={17} /></button></div></div>
            <div className="result-summary"><div><span>任务状态</span><strong><span className="success-dot" /> 已完成</strong></div><div><span>缓冲距离</span><strong>{typeof distanceMetres === "number" ? distanceMetres.toLocaleString() + " m" : Number(distance).toLocaleString() + " " + unit}</strong></div><div><span>几何类型</span><strong>Polygon</strong></div><div><span>任务编号</span><strong className="mono">{run?.id.slice(0, 12)}</strong></div></div>
          </section>}
        </main>

        <aside className={"sidebar task-sidebar " + (!rightOpen ? "collapsed " : "") + (mobilePanel === "task" ? "mobile-visible" : "")}>
          <div className="panel-heading task-heading"><div><span className="eyebrow">GEO INTELLIGENCE</span><h2><Sparkles size={19} /> 地理任务</h2></div><button className="icon-button desktop-only" title="收起任务面板" onClick={() => setRightOpen(false)}><PanelRightClose size={18} /></button><button className="icon-button mobile-only" aria-label="关闭面板" onClick={() => setMobilePanel("none")}><X size={18} /></button></div>
          <div className="task-scroll">
            <div className="intro-card"><div className="intro-icon"><Activity size={18} /></div><div><strong>从空间问题出发</strong><p>选择地图位置，设置距离，生成可检查的缓冲区成果。</p></div></div>
            <div className="form-section"><div className="form-section-head"><span className="step-number">01</span><h3>分析上下文</h3></div>
              <div className={"context-card " + (point ? "selected" : "")}><MapPin size={18} /><div><strong>{point ? "已选择中心点" : "尚未选择位置"}</strong><span>{point ? formatCoordinate(point[1], "N", "S") + " · " + formatCoordinate(point[0], "E", "W") : "请点击地图上的任意位置"}</span></div>{point && <button className="clear-point" title="清除位置" onClick={() => selectPoint(null)}><X size={15} /></button>}</div>
            </div>
            <div className="form-section"><div className="form-section-head"><span className="step-number">02</span><h3>设置分析参数</h3></div>
              <label className="field-label" htmlFor="distance">缓冲距离</label><div className="distance-input"><input id="distance" type="number" min="0.001" step="any" value={distance} onChange={event => { setDistance(event.target.value); clearPreviousResult(); }} /><select aria-label="距离单位" value={unit} onChange={event => { setUnit(event.target.value as "km" | "m"); clearPreviousResult(); }}><option value="km">千米</option><option value="m">米</option></select></div>
              <label className="field-label prompt-label" htmlFor="prompt">任务描述 <span>Jev 识别工具；参数仍以表单为准</span></label><textarea id="prompt" rows={3} placeholder="例如：为当前选中位置建立 1 公里缓冲区" value={prompt} onChange={event => { setPrompt(event.target.value); decisionRevision.current += 1; setDecision(null); setDecisionError(""); }} />
              <button className="jev-button" onClick={() => void identifyTask()} disabled={decisionBusy || !jevConfigured}>{decisionBusy ? "Jev 正在判断…" : jevConfigured ? "用 Jev 判断工具" : "Jev 尚未配置"}</button>
              {decision && <div className="decision-card"><div className="decision-title"><Sparkles size={14} /> Jev 判断 <span>{decision.model}</span></div><strong>{decision.choice === "unsupported" ? "当前注册工具无法完成该描述" : decision.choice + " · 缓冲区分析"}</strong><small>选择明确度 {Math.round(decision.confidence * 100)}%；这是候选分布的集中程度，不代表任务成功率。</small></div>}
              {decisionError && <div className="decision-error" role="alert">{decisionError}</div>}
              <div className="tool-hint"><Settings2 size={14} /><span>执行工具：{tools.some(tool => tool.id === "vector.buffer") ? "vector.buffer" : "等待服务提供工具"}</span></div>
              <p className="jev-privacy-note">点击 Jev 判断后，任务文字与工具描述将发送至 TypeSafe；系统不会自动附带当前地图坐标或图层数据。</p>
            </div>
            {error && <div className="error-message" role="alert">{error}</div>}
            {run && <div className={"run-card " + run.status}><span className="run-indicator" /><div><strong>{run.status === "succeeded" ? "分析已完成" : run.status === "failed" ? "分析失败" : "正在执行分析"}</strong><small>任务 {run.id.slice(0, 12)} · {run.tool_id}</small></div></div>}
            <button className="run-button" onClick={() => void execute()} disabled={busy || service !== "online"}><Play size={17} fill="currentColor" />{busy ? "正在分析…" : "运行缓冲区分析"}<span>↗</span></button>
            <div className="task-footer-note"><Sparkles size={14} /> 当前原型已接入缓冲区服务接口，其他 GIS 能力将逐步扩展。</div>
          </div>
        </aside>
        {!rightOpen && <button className="reopen-panel reopen-right icon-button desktop-only" title="打开任务面板" onClick={() => setRightOpen(true)}><Sparkles size={18} /></button>}
      </div>
      {mobilePanel !== "none" && <button className="mobile-scrim" aria-label="关闭侧栏" onClick={() => setMobilePanel("none")} />}
      <nav className="mobile-bottom-nav"><button onClick={() => setMobilePanel("layers")}><Layers3 size={20} /><span>图层</span></button><button onClick={() => setMobilePanel("none")}><Search size={20} /><span>地图</span></button><button onClick={() => setMobilePanel("task")}><Sparkles size={20} /><span>任务</span></button></nav>
    </div>
  );
}
