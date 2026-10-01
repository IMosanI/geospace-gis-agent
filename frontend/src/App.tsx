import { useCallback, useEffect, useRef, useState } from "react";
import { Database, Layers3, Play, ScanSearch, SquareStack, GitBranch } from "lucide-react";
import { MapViewport, type MapHandle } from "./components/MapViewport";
import {
  MenuBar,
  PanelRail,
  DockPanel,
  StatusBar,
  type Menu,
} from "./components/WorkbenchShell";
import {
  AnalysisPanel,
  BottomPanel,
  HelpPanel,
  InspectPanel,
  ResourcePanel,
} from "./components/Panels";
import { WorkflowPanel } from "./components/WorkflowPanel";
import { useGeoWorkspace } from "./hooks/useGeoWorkspace";
import type { Artifact, Position } from "./types";
import { mapArtifact } from "./types";

const leftItems = [
  { id: "browser", label: "浏览", icon: <Database size={16} /> },
  { id: "layers", label: "图层", icon: <Layers3 size={16} /> },
  { id: "results", label: "成果", icon: <SquareStack size={16} /> },
];
const rightItems = [
  { id: "analysis", label: "分析", icon: <Play size={16} /> },
  { id: "workflow", label: "流程", icon: <GitBranch size={16} /> },
  { id: "inspect", label: "检查", icon: <ScanSearch size={16} /> },
];
export default function App() {
  const workspace = useGeoWorkspace();
  const map = useRef<MapHandle>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const coordinate = useRef<HTMLSpanElement>(null);
  const zoom = useRef<HTMLSpanElement>(null);
  const [width, setWidth] = useState(() => window.innerWidth);
  const [leftTab, setLeftTab] = useState<"browser" | "layers" | "results">(
    "browser",
  );
  const [rightTab, setRightTab] = useState<"analysis" | "workflow" | "inspect">("analysis");
  const [leftOpen, setLeftOpen] = useState(() => window.innerWidth > 800);
  const [rightOpen, setRightOpen] = useState(false);
  const [leftWidth, setLeftWidth] = useState(264);
  const [rightWidth, setRightWidth] = useState(312);
  const [bottomOpen, setBottomOpen] = useState(false);
  const [bottomTab, setBottomTab] = useState<"properties" | "logs">(
    "properties",
  );
  const [showPoint, setShowPoint] = useState(true);
  const [showBuffer, setShowBuffer] = useState(true);
  const [showInput, setShowInput] = useState(true);
  const [picking, setPicking] = useState(false);
  const [help, setHelp] = useState<
    "project" | "usage" | "shortcuts" | "limits" | null
  >(null);
  useEffect(() => {
    const resize = () => setWidth(window.innerWidth);
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);
  useEffect(() => {
    if (width <= 800) {
      setLeftOpen(false);
      setRightOpen(false);
    } else if (width <= 1100 && leftOpen && rightOpen) setLeftOpen(false);
  }, [width]);
  useEffect(() => {
    if (!help) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setHelp(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [help]);
  const openLeft = (tab: "browser" | "layers" | "results") => {
    if (leftOpen && leftTab === tab) {
      setLeftOpen(false);
      return;
    }
    setLeftTab(tab);
    setLeftOpen(true);
    if (width <= 1100) setRightOpen(false);
  };
  const openRight = (tab: "analysis" | "workflow" | "inspect") => {
    if (rightOpen && rightTab === tab) {
      setRightOpen(false);
      return;
    }
    setRightTab(tab);
    setRightOpen(true);
    if (width <= 1100) setLeftOpen(false);
  };
  const ensureLeft = (tab: "browser" | "layers" | "results") => {
    setLeftTab(tab);
    setLeftOpen(true);
    if (width <= 1100) setRightOpen(false);
  };
  const ensureRight = (tab: "analysis" | "workflow" | "inspect") => {
    setRightTab(tab);
    setRightOpen(true);
    if (width <= 1100) setLeftOpen(false);
  };
  const selectPoint = useCallback(
    (point: Position) => {
      workspace.selectPoint(point);
      setShowPoint(true);
      setBottomOpen(false);
      setPicking(false);
    },
    [workspace.selectPoint],
  );
  const metrics = useCallback((point: Position | null, currentZoom: number) => {
    if (coordinate.current)
      coordinate.current.textContent = point
        ? point[1].toFixed(5) + ", " + point[0].toFixed(5)
        : "—";
    if (zoom.current) zoom.current.textContent = currentZoom.toFixed(1);
  }, []);
  const startPicking = () => {
    setPicking(true);
    if (width <= 800) {
      setLeftOpen(false);
      setRightOpen(false);
    }
  };
  useEffect(() => {
    if (!workspace.inputData) return;
    setShowInput(true);
    map.current?.fitResult(workspace.inputData);
  }, [workspace.inputData]);
  const focusResult = () => {
    const data = mapArtifact(workspace.artifact);
    if (data) map.current?.fitResult(data);
  };
  const focusInput = () => {
    if (workspace.inputData) map.current?.fitResult(workspace.inputData);
  };
  const openInput = () => {
    workspace.setAttributeView("input");
    setBottomTab("properties");
    setBottomOpen(true);
  };
  const run = () =>
    void workspace.execute((feature) => {
      setShowBuffer(true);
      setBottomTab("properties");
      setBottomOpen(true);
      setLeftOpen(false);
      setRightOpen(false);
      const data = mapArtifact(feature);
      if (data) map.current?.fitResult(data);
    });
  const openStepResult = (artifact: Artifact) => {
    setShowBuffer(true);
    setBottomTab("properties");
    setBottomOpen(true);
    const data = mapArtifact(artifact);
    if (data) map.current?.fitResult(data);
  };
  const runWorkflow = () => void workspace.executeWorkflow(openStepResult);
  const reset = () => {
    workspace.reset();
    setBottomOpen(false);
    setPicking(false);
    map.current?.resetView();
  };
  const showResult = () => {
    if (workspace.artifact) {
      workspace.setAttributeView("result");
      setBottomTab("properties");
      setBottomOpen(true);
    }
  };
  const toolsAvailable = workspace.tools.some(
    (tool) => tool.id === "vector.buffer",
  );
  const menus: Menu[] = [
    {
      label: "项目",
      items: [
        { label: "导入 GeoJSON", action: () => fileInput.current?.click() },
        {
          label: "加载合成样例",
          action: () => {
            ensureLeft("browser");
            void workspace.loadSample();
          },
        },
        { label: "数据目录", action: () => ensureLeft("browser") },
        { label: "重置当前分析（清除结果）", action: reset, danger: true },
        { label: "当前项目说明", action: () => setHelp("project") },
      ],
    },
    {
      label: "编辑",
      items: [
        { label: "在地图上选点", action: startPicking },
        {
          label: "清除当前选择",
          action: () => {
            workspace.selectPoint(null);
            setBottomOpen(false);
          },
          disabled: !workspace.point,
          reason: "尚未选点",
        },
        {
          label: "清除分析成果",
          action: () => {
            workspace.clearArtifact();
            setBottomOpen(false);
          },
          disabled: !workspace.artifact,
          reason: "暂无成果",
        },
      ],
    },
    {
      label: "视图",
      items: [
        { label: "浏览器面板", action: () => openLeft("browser") },
        { label: "图层面板", action: () => openLeft("layers") },
        { label: "分析面板", action: () => openRight("analysis") },
        { label: "流程面板", action: () => openRight("workflow") },
        { label: "成果面板", action: () => openLeft("results") },
        {
          label: "底部记录",
          action: () => {
            setBottomTab("logs");
            setBottomOpen(true);
          },
        },
        { label: "重置地图视野", action: () => map.current?.resetView() },
        {
          label: "展开地图",
          action: () => {
            setLeftOpen(false);
            setRightOpen(false);
            setBottomOpen(false);
          },
        },
      ],
    },
    {
      label: "处理",
      items: [
        {
          label: "点缓冲区",
          action: () => {
            workspace.setToolId("vector.buffer");
            ensureRight("analysis");
          },
          disabled: !toolsAvailable,
          reason: "服务未注册",
        },
        {
          label: "数据摘要",
          action: () => {
            workspace.setToolId("data.describe");
            ensureRight("analysis");
          },
          disabled: !workspace.tools.some(
            (tool) => tool.id === "data.describe",
          ),
          reason: "服务未注册",
        },
        {
          label: "数据查询",
          action: () => {
            workspace.setToolId("vector.query");
            ensureRight("analysis");
          },
          disabled: !workspace.tools.some((tool) => tool.id === "vector.query"),
          reason: "服务未注册",
        },
        {
          label: "面掩膜叠加",
          action: () => { workspace.setToolId("vector.intersection"); ensureRight("analysis"); },
          disabled: !workspace.tools.some(tool => tool.id === "vector.intersection"),
          reason: "服务未注册",
        },
        { label: "四步流程模板", action: () => ensureRight("workflow") },
        {
          label: "Jev 工具识别",
          action: () => ensureRight("analysis"),
          disabled: !workspace.jevConfigured,
          reason: "Jev 未配置",
        },
        { label: "查看注册工具", action: () => ensureLeft("browser") },
      ],
    },
    {
      label: "导出",
      items: [
        {
          label:
            workspace.artifact?.type === "DatasetSummary"
              ? "当前摘要 · JSON"
              : "当前成果 · 完整 GeoJSON",
          action: workspace.download,
          disabled: !workspace.artifact,
          reason: "暂无成果",
        },
        {
          label: "源数据 · 完整 GeoJSON",
          action: workspace.downloadInput,
          disabled: !workspace.inputData,
          reason: "未加载数据",
        },
      ],
    },
    {
      label: "帮助",
      items: [
        { label: "操作说明", action: () => setHelp("usage") },
        { label: "快捷键", action: () => setHelp("shortcuts") },
        { label: "能力边界", action: () => setHelp("limits") },
      ],
    },
  ];
  return (
    <div className="app-shell">
      <input
        ref={fileInput}
        type="file"
        accept=".geojson,.json,application/geo+json,application/json"
        hidden
        aria-label="导入 GeoJSON 文件"
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) {
            ensureLeft("browser");
            void workspace.uploadFile(file);
          }
        }}
      />
      <header className="topbar">
        <div className="brand">
          GEOSPACE<span className="brand-slash">/</span>
        </div>
        <MenuBar menus={menus} />
        <div className="topbar-end">
          <span>空间分析工作区</span>
        </div>
      </header>
      <div className="workspace">
        <PanelRail
          side="left"
          items={leftItems}
          active={leftOpen ? leftTab : null}
          onSelect={(id) => openLeft(id as typeof leftTab)}
        />
        {leftOpen && (
          <DockPanel
            side="left"
            title={
              { browser: "浏览器", layers: "图层", results: "成果" }[leftTab]
            }
            width={leftWidth}
            onResize={setLeftWidth}
            onClose={() => setLeftOpen(false)}
          >
            <ResourcePanel
              mode={leftTab}
              workspace={workspace}
              showPoint={showPoint}
              showBuffer={showBuffer}
              showInput={showInput}
              setShowInput={setShowInput}
              onImportFile={() => fileInput.current?.click()}
              onFocusInput={focusInput}
              onOpenInput={openInput}
              setShowPoint={setShowPoint}
              setShowBuffer={setShowBuffer}
              onSelectMode={startPicking}
              onFocusPoint={() =>
                workspace.point && map.current?.focusPoint(workspace.point)
              }
              onFocusResult={focusResult}
              onOpenResults={showResult}
            />
          </DockPanel>
        )}
        <div className="center-column">
          <main className="map-region">
            <MapViewport
              ref={map}
              point={workspace.point}
              artifact={mapArtifact(workspace.artifact)}
              inputData={workspace.inputData}
              showInput={showInput}
              showPoint={showPoint}
              showBuffer={showBuffer}
              onSelect={selectPoint}
              onMetrics={metrics}
              picking={picking}
            />
            <div className="map-hint">
              {picking
                ? "选点模式 / 点击地图"
                : !workspace.dataset && mapArtifact(workspace.artifact)
                  ? "当前成果 / " + (workspace.artifact?.type === "FeatureCollection" ? workspace.artifact.features.length : 1) + " 条 · 橙色分析结果"
                  : workspace.dataset
                  ? workspace.dataset.name +
                    " / " +
                    workspace.dataset.feature_count +
                    " 条 · 蓝色源数据"
                  : workspace.point
                    ? "中心点已选 / 点击地图重新选择"
                    : "导入 GeoJSON 或点击地图选择中心点"}
            </div>
          </main>
          {bottomOpen && (
            <BottomPanel
              tab={bottomTab}
              setTab={setBottomTab}
              workspace={workspace}
              onClose={() => setBottomOpen(false)}
              onFocus={focusResult}
              onFocusInput={focusInput}
            />
          )}
        </div>
        {rightOpen && (
          <DockPanel
            side="right"
            title={{analysis: "分析", workflow: "流程", inspect: "成果检查"}[rightTab]}
            width={rightWidth}
            onResize={setRightWidth}
            onClose={() => setRightOpen(false)}
          >
            {rightTab === "analysis" ? (
              <AnalysisPanel
                workspace={workspace}
                onRun={run}
                onSelectMode={startPicking}
              />
            ) : rightTab === "workflow" ? (
              <WorkflowPanel workspace={workspace} onRun={runWorkflow} onResult={openStepResult} />
            ) : (
              <InspectPanel artifact={workspace.artifact} run={workspace.run} />
            )}
          </DockPanel>
        )}
        <PanelRail
          side="right"
          items={rightItems}
          active={rightOpen ? rightTab : null}
          onSelect={(id) => openRight(id as typeof rightTab)}
        />
        {width <= 800 && (leftOpen || rightOpen) && (
          <button
            className="mobile-scrim"
            aria-label="关闭侧面板"
            onClick={() => {
              setLeftOpen(false);
              setRightOpen(false);
            }}
          />
        )}
      </div>
      <StatusBar
        coordinateRef={coordinate}
        zoomRef={zoom}
        selection={
          workspace.dataset
            ? workspace.dataset.name
            : workspace.point
              ? "中心点"
              : "—"
        }
        service={workspace.service}
        onReconnect={() => void workspace.refreshService()}
      />
      {help && <HelpPanel section={help} onClose={() => setHelp(null)} />}
    </div>
  );
}
