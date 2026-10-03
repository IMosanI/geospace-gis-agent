import { useId } from "react";
import { Play, Download } from "lucide-react";
import type { DatasetDescriptor } from "../types";
import type { ToolDraft, ToolId, ToolSession } from "../lib/toolSessions";
import { exportPayload } from "../lib/workflow";

export { TOOL_TITLES } from "../modules/registry";
import { TOOL_TITLES } from "../modules/registry";
import { webTool } from "../modules/webTools";
export { DataSourceField } from "./DataSourceField";
export function ToolForm({ toolId, session, datasets, service, registered, onPatch, onPick, onRun, onView }: {
  toolId: ToolId; session: ToolSession; datasets: DatasetDescriptor[]; service: string; registered: boolean;
  onPatch: (patch: Partial<ToolDraft>) => void; onPick: () => void; onRun: () => void; onView: () => void;
}) {
  const id = useId(), draft = session.draft;
  const Parameters = webTool(toolId)?.Parameters;
  if (!Parameters) return <p className="message error">此工具尚无兼容的 Web 参数表单。</p>;
  const changed = !!session.artifact && session.resultRevision !== session.revision;
  return <div className="analysis-layout tool-form-layout">
    <div className="panel-stack analysis-panel">
      <div className="section-label">01 / 独立输入 <span>草稿 #{session.revision}</span></div>
      <p className="muted">来源只在首次打开时取自当前目录选择；此后的参数与其他工具独立。</p>
      <Parameters draft={draft} datasets={datasets} onPatch={onPatch} onPick={onPick} />
      <label className="field-label spaced" htmlFor={id + "-prompt"}>运行备注（可选）</label>
      <textarea id={id + "-prompt"} rows={2} value={draft.prompt} onChange={event => onPatch({prompt: event.target.value})} placeholder="记录本次计算目的" />
      {session.artifact && <div className="last-run-block">
        <div className="section-label">最近成功成果 <span>{changed ? "输入已修改" : "与当前输入一致"}</span></div>
        <p className="muted">{session.run?.id} · {session.artifact.type === "FeatureCollection" ? session.artifact.features.length + " 条" : session.artifact.type} · 运行草稿 #{session.resultRevision}</p>
        {changed && <p className="message">下方成果来自上次运行，当前草稿尚未生成新成果。</p>}
        <div className="panel-actions"><button onClick={onView}>查看成果 / 地图与属性</button><button onClick={() => session.artifact && exportPayload(session.artifact, "result-" + session.run?.id, session.artifact.type === "DatasetSummary")}><Download size={14} />导出上次成果</button></div>
      </div>}
    </div>
    <div className="analysis-footer">
      <div className="analysis-feedback" aria-live="polite">
        {service !== "online" && <p className="message error">{service === "checking" ? "正在连接处理服务。" : "服务未连接，请从状态栏重连。"}</p>}
        {service === "online" && !registered && <p className="message error">服务未注册此工具。</p>}
        {session.error && <p className="message error" role="alert">{session.error}</p>}
        {session.busy && <p className="message" role="status">计算中；切换或关闭窗口后仍会记录服务响应。</p>}
        {!session.busy && session.run && <p className="muted" role="status">上次任务 {session.run.id} · {session.run.status}{changed ? " / 输入已修改" : ""}</p>}
      </div>
      <button className="wide-button primary" onClick={onRun} disabled={session.busy || service !== "online" || !registered}><Play size={15} />{session.busy ? "运行中…" : "运行" + TOOL_TITLES[toolId]}</button>
    </div>
  </div>;
}
