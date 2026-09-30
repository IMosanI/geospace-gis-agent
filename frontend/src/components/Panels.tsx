import { useEffect, useRef } from "react";
import {
  Download,
  LocateFixed,
  MousePointer2,
  Play,
  RotateCcw,
  X,
} from "lucide-react";
import type { BufferFeature, Run, Tool } from "../types";
import { coordinateText } from "../types";
import type { useGeoWorkspace } from "../hooks/useGeoWorkspace";

type Workspace = ReturnType<typeof useGeoWorkspace>;
export function ResourcePanel({
  mode,
  workspace,
  showPoint,
  showBuffer,
  setShowPoint,
  setShowBuffer,
  onSelectMode,
  onFocusPoint,
  onFocusResult,
  onOpenResults,
}: {
  mode: "browser" | "layers" | "results";
  workspace: Workspace;
  showPoint: boolean;
  showBuffer: boolean;
  setShowPoint: (value: boolean) => void;
  setShowBuffer: (value: boolean) => void;
  onSelectMode: () => void;
  onFocusPoint: () => void;
  onFocusResult: () => void;
  onOpenResults: () => void;
}) {
  if (mode === "browser")
    return (
      <div className="panel-stack">
        <div className="section-label">当前项目 / 工作区</div>
        <div className="tree-row">
          <span className="tree-mark">▾</span>
          <strong>GeoSpace 原型</strong>
        </div>
        <div className="tree-row nested">
          <span className="tree-mark">▸</span>OpenStreetMap{" "}
          <small>在线瓦片</small>
        </div>
        <div className="section-label spaced">
          注册工具 <span>{workspace.tools.length}</span>
        </div>
        {workspace.tools.length ? (
          workspace.tools.map((tool) => (
            <div className="tool-row" key={tool.id}>
              <code>{tool.id}</code>
              <span>{tool.description || tool.name}</span>
            </div>
          ))
        ) : (
          <p className="muted">
            {workspace.service === "offline"
              ? "服务未连接，工具列表不可用。"
              : "正在读取工具列表。"}
          </p>
        )}
        <div className="panel-actions">
          <button onClick={onSelectMode}>
            <MousePointer2 size={14} /> 地图选点
          </button>
          <button onClick={() => void workspace.refreshService()}>
            <RotateCcw size={14} /> 重连
          </button>
        </div>
      </div>
    );
  if (mode === "layers")
    return (
      <div className="panel-stack">
        <div className="section-label">
          地图图层{" "}
          <span>
            {1 + Number(!!workspace.point) + Number(!!workspace.artifact)}
          </span>
        </div>
        <div className="layer-line">
          <span className="layer-swatch base" />
          <span>
            OpenStreetMap<small>栅格底图</small>
          </span>
          <span className="layer-tag">可见</span>
        </div>
        {workspace.point && (
          <div className="layer-line">
            <input
              aria-label="显示中心点"
              type="checkbox"
              checked={showPoint}
              onChange={(event) => setShowPoint(event.target.checked)}
            />
            <span>
              中心点<small>Point · {coordinateText(workspace.point)}</small>
            </span>
            <button
              className="inline-icon"
              aria-label="定位中心点"
              onClick={onFocusPoint}
            >
              <LocateFixed size={15} />
            </button>
          </div>
        )}
        {workspace.artifact && (
          <div className="layer-line">
            <input
              aria-label="显示缓冲区"
              type="checkbox"
              checked={showBuffer}
              onChange={(event) => setShowBuffer(event.target.checked)}
            />
            <span>
              缓冲结果<small>Polygon · GeoJSON</small>
            </span>
            <button
              className="inline-icon"
              aria-label="定位缓冲结果"
              onClick={onFocusResult}
            >
              <LocateFixed size={15} />
            </button>
          </div>
        )}
        {!workspace.point && (
          <p className="muted">
            点击地图选择中心点，然后在右侧分析面板运行缓冲区。
          </p>
        )}
        <div className="panel-actions">
          <button onClick={onSelectMode}>
            <MousePointer2 size={14} /> 地图选点
          </button>
        </div>
      </div>
    );
  return (
    <ResultsPanel
      artifact={workspace.artifact}
      run={workspace.run}
      tools={workspace.tools}
      download={workspace.download}
      onFocus={onFocusResult}
      onOpenDetails={onOpenResults}
    />
  );
}
export function AnalysisPanel({
  workspace,
  onRun,
  onSelectMode,
}: {
  workspace: Workspace;
  onRun: () => void;
  onSelectMode: () => void;
}) {
  const supported = workspace.tools.some((tool) => tool.id === "vector.buffer");
  const matched = workspace.decision?.choice === "vector.buffer";
  return (
    <div className="analysis-layout">
      <div className="panel-stack analysis-panel">
        <div className="section-label">01 / 空间上下文</div>
        <div className="context-line">
          <span>中心点</span>
          <strong>{coordinateText(workspace.point)}</strong>
        </div>
        <div className="panel-actions">
          <button onClick={onSelectMode}>
            <MousePointer2 size={14} /> 在地图上选点
          </button>
          {workspace.point && (
            <button onClick={() => workspace.selectPoint(null)}>
              清除选择
            </button>
          )}
        </div>
        <div className="section-label spaced">02 / 缓冲参数</div>
        <label className="field-label" htmlFor="distance">
          距离
        </label>
        <div className="distance-control">
          <input
            id="distance"
            type="number"
            min="0.001"
            step="any"
            value={workspace.distance}
            onChange={(event) => workspace.setDistance(event.target.value)}
          />
          <select
            aria-label="距离单位"
            value={workspace.unit}
            onChange={(event) =>
              workspace.setUnit(event.target.value as "km" | "m")
            }
          >
            <option value="km">千米</option>
            <option value="m">米</option>
          </select>
        </div>
        <label className="field-label spaced" htmlFor="prompt">
          任务描述
        </label>
        <textarea
          id="prompt"
          rows={4}
          value={workspace.prompt}
          placeholder="例如：为选中位置建立 1 公里缓冲区"
          onChange={(event) => workspace.setPrompt(event.target.value)}
        />
        <p className="muted">
          点击 Jev 识别会把任务文字发送至
          TypeSafe。执行时的距离与单位以表单为准。
        </p>
        <button
          className="wide-button secondary"
          onClick={() => void workspace.identify()}
          disabled={!workspace.jevConfigured || workspace.decisionBusy}
        >
          {workspace.decisionBusy
            ? "Jev 识别中…"
            : workspace.jevConfigured
              ? "Jev 识别工具"
              : "Jev 未配置"}
        </button>
        {workspace.decision && (
          <div className={"decision-line" + (matched ? " success" : "")}>
            {workspace.decision.choice === "unsupported"
              ? "当前注册工具不支持该描述"
              : "匹配：" + workspace.decision.choice}
            <details>
              <summary>识别详情</summary>
              <dl>
                <dt>模型</dt>
                <dd>{workspace.decision.model}</dd>
                <dt>置信度</dt>
                <dd>{Math.round(workspace.decision.confidence * 100)}%</dd>
                <dt>决策范围</dt>
                <dd>{workspace.decision.decision_scope}</dd>
              </dl>
              <p className="muted">该数值描述候选分布，不代表任务成功率。</p>
            </details>
          </div>
        )}
        {workspace.decisionError && (
          <p className="message error" role="alert">
            {workspace.decisionError}
          </p>
        )}
        <div className="section-label spaced">03 / 执行</div>
        <div className="context-line">
          <span>工具</span>
          <code>{supported ? "vector.buffer" : "未注册"}</code>
        </div>
      </div>
      <div className="analysis-footer">
        {(workspace.error || workspace.run) && (
          <div className="analysis-feedback">
            {workspace.error && (
              <p className="message error" role="alert">
                {workspace.error}
              </p>
            )}
            {workspace.run && (
              <p className="message" role="status">
                任务 {workspace.run.id} · {workspace.run.status}
              </p>
            )}
          </div>
        )}
        <button
          className="wide-button primary"
          onClick={onRun}
          disabled={workspace.busy || workspace.service !== "online"}
        >
          <Play size={15} /> {workspace.busy ? "分析运行中…" : "运行点缓冲区"}
        </button>
      </div>
    </div>
  );
}
export function ResultsPanel({
  artifact,
  run,
  tools,
  download,
  onFocus,
  onOpenDetails,
}: {
  artifact: BufferFeature | null;
  run: Run | null;
  tools: Tool[];
  download: () => void;
  onFocus: () => void;
  onOpenDetails: () => void;
}) {
  if (!artifact || !run)
    return (
      <div className="panel-stack">
        <div className="section-label">本次成果</div>
        <p className="muted">
          暂无成果。选择中心点并执行缓冲分析后，成果会显示在这里。
        </p>
      </div>
    );
  return (
    <div className="panel-stack">
      <div className="section-label">
        本次成果 <span>1</span>
      </div>
      <div className="result-entry">
        <strong>缓冲区 / {artifact.geometry.type}</strong>
        <dl className="result-metadata">
          <dt>任务 ID</dt>
          <dd>{run.id}</dd>
          <dt>工具</dt>
          <dd>
            {tools.find((tool) => tool.id === run.tool_id)?.name || run.tool_id}
          </dd>
          <dt>距离</dt>
          <dd>
            {typeof artifact.properties?.distance_m === "number"
              ? artifact.properties.distance_m.toLocaleString() + " m"
              : "—"}
          </dd>
        </dl>
      </div>
      <div className="panel-actions">
        <button onClick={onFocus}>
          <LocateFixed size={14} /> 定位
        </button>
        <button onClick={download}>
          <Download size={14} /> GeoJSON
        </button>
      </div>
      <button className="wide-button secondary" onClick={onOpenDetails}>
        查看属性与记录
      </button>
    </div>
  );
}
export function InspectPanel({
  artifact,
  run,
}: {
  artifact: BufferFeature | null;
  run: Run | null;
}) {
  return (
    <div className="panel-stack">
      <div className="section-label">成果检查</div>
      {artifact && run ? (
        <table className="data-table">
          <tbody>
            <tr>
              <th>任务 ID</th>
              <td>{run.id}</td>
            </tr>
            <tr>
              <th>工具</th>
              <td>{run.tool_id}</td>
            </tr>
            <tr>
              <th>几何</th>
              <td>{artifact.geometry.type}</td>
            </tr>
            <tr>
              <th>距离</th>
              <td>
                {typeof artifact.properties?.distance_m === "number"
                  ? artifact.properties.distance_m + " m"
                  : "—"}
              </td>
            </tr>
          </tbody>
        </table>
      ) : (
        <p className="muted">运行缓冲分析后可检查成果属性。</p>
      )}
    </div>
  );
}
export function BottomPanel({
  tab,
  setTab,
  workspace,
  onClose,
  onFocus,
}: {
  tab: "properties" | "logs";
  setTab: (tab: "properties" | "logs") => void;
  workspace: Workspace;
  onClose: () => void;
  onFocus: () => void;
}) {
  const feature = workspace.artifact;
  return (
    <section className="bottom-panel" aria-label="成果与记录">
      <div className="bottom-tabs">
        <button
          className={tab === "properties" ? "active" : ""}
          onClick={() => setTab("properties")}
        >
          属性
        </button>
        <button
          className={tab === "logs" ? "active" : ""}
          onClick={() => setTab("logs")}
        >
          运行记录 <span>{workspace.logs.length}</span>
        </button>
        <div className="bottom-tab-actions">
          {feature && (
            <button onClick={onFocus}>
              <LocateFixed size={14} /> 定位
            </button>
          )}
          {feature && (
            <button onClick={workspace.download}>
              <Download size={14} /> GeoJSON
            </button>
          )}
          <button aria-label="关闭底部面板" onClick={onClose}>
            <X size={16} />
          </button>
        </div>
      </div>
      <div className="bottom-content">
        {tab === "properties" ? (
          feature ? (
            <table className="data-table">
              <thead>
                <tr>
                  <th>属性</th>
                  <th>值</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>任务 ID</td>
                  <td>{workspace.run?.id}</td>
                </tr>
                <tr>
                  <td>工具</td>
                  <td>{workspace.run?.tool_id}</td>
                </tr>
                <tr>
                  <td>几何类型</td>
                  <td>{feature.geometry.type}</td>
                </tr>
                {Object.entries(feature.properties || {}).map(
                  ([key, value]) => (
                    <tr key={key}>
                      <td>{key}</td>
                      <td>
                        {typeof value === "object"
                          ? JSON.stringify(value)
                          : String(value)}
                      </td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          ) : (
            <p className="muted">暂无成果属性。</p>
          )
        ) : workspace.logs.length ? (
          <table className="data-table log-table">
            <thead>
              <tr>
                <th>时间</th>
                <th>动作 / 结果</th>
              </tr>
            </thead>
            <tbody>
              {workspace.logs.map((entry) => (
                <tr key={entry.id}>
                  <td>{entry.time}</td>
                  <td className={entry.tone || ""}>{entry.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="muted">本次会话暂无运行记录。</p>
        )}
      </div>
    </section>
  );
}
export function HelpPanel({
  section,
  onClose,
}: {
  section: "project" | "usage" | "shortcuts" | "limits";
  onClose: () => void;
}) {
  const dialog = useRef<HTMLElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  useEffect(() => {
    returnFocus.current = document.activeElement as HTMLElement;
    dialog.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Tab" || !dialog.current) return;
      const focusable = Array.from(
        dialog.current.querySelectorAll<HTMLElement>(
          "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])",
        ),
      ).filter((element) => !element.hasAttribute("disabled"));
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      returnFocus.current?.focus();
    };
  }, []);
  const content = {
    project: [
      "当前项目",
      "GeoSpace 是点缓冲区分析工作台。当前地图使用 OpenStreetMap 在线瓦片，计算由服务端 vector.buffer 完成。",
    ],
    usage: [
      "操作说明",
      "点击地图选择中心点。打开右侧“分析”面板设置距离和单位，运行后可在成果面板下载 GeoJSON。Jev 可根据任务描述识别工具。",
    ],
    shortcuts: [
      "快捷键",
      "Esc 关闭菜单或说明；菜单内使用上下方向键选择项目，Enter 执行。左右侧标签栏可通过 Tab 聚焦和 Enter 操作。",
    ],
    limits: [
      "当前能力边界",
      "当前仅执行点缓冲区。Jev 只识别已注册工具，不自动推断表单参数。成果保留在当前会话内，修改输入会清除旧成果。",
    ],
  }[section];
  return (
    <div
      className="help-backdrop"
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        ref={dialog}
        className="help-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={content[0]}
      >
        <div className="dock-heading">
          <strong>{content[0]}</strong>
          <button
            className="icon-button"
            aria-label="关闭说明"
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </div>
        <p>{content[1]}</p>
        <button className="wide-button secondary" onClick={onClose}>
          关闭
        </button>
      </section>
    </div>
  );
}
