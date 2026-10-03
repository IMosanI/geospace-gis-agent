import { useId } from "react";
import { Play, MousePointer2, Download } from "lucide-react";
import { SourceMetadata } from "./SourceMetadata";
import { QueryFields } from "./Panels";
import { coordinateText } from "../types";
import type { DatasetDescriptor } from "../types";
import type { ToolDraft, ToolId, ToolSession } from "../lib/toolSessions";
import { polygonMask, exportPayload } from "../lib/workflow";

export const TOOL_TITLES: Record<ToolId, string> = {
  "vector.buffer": "缓冲区", "vector.query": "空间 / 属性查询",
  "vector.intersection": "面掩膜相交", "data.describe": "数据摘要",
};
export function DataSourceField({ label, value, datasets, onChange, mask = false }: {
  label: string; value: string; datasets: DatasetDescriptor[]; onChange: (id: string) => void; mask?: boolean;
}) {
  const id = useId();
  const selected = datasets.find(item => item.id === value);
  return <div className="tool-source">
    <label className="field-label" htmlFor={id}>{label}</label>
    <select id={id} className="form-control" value={value} onChange={event => onChange(event.target.value)}>
      <option value="">选择目录数据</option>
      {value && !selected && <option value={value}>已不在目录中 / {value}</option>}
      {datasets.map(item => <option key={item.id} value={item.id} disabled={mask && !polygonMask(item)}>{item.name} · {item.feature_count} 条{mask && !polygonMask(item) ? "（须为面）" : ""}</option>)}
    </select>
    <SourceMetadata source={selected?.source} />
    {selected && <p className="source-metadata">{selected.geometry_types.join(" / ") || "空集"} · {selected.feature_count} 条 · 内容版本 {selected.version}<br /><code>{selected.id}</code> · WGS84</p>}
  </div>;
}
export function ToolForm({ toolId, session, datasets, service, registered, onPatch, onPick, onRun, onView }: {
  toolId: ToolId; session: ToolSession; datasets: DatasetDescriptor[]; service: string; registered: boolean;
  onPatch: (patch: Partial<ToolDraft>) => void; onPick: () => void; onRun: () => void; onView: () => void;
}) {
  const id = useId(), draft = session.draft;
  const source = datasets.find(item => item.id === draft.sourceId);
  const changed = !!session.artifact && session.resultRevision !== session.revision;
  return <div className="analysis-layout tool-form-layout">
    <div className="panel-stack analysis-panel">
      <div className="section-label">01 / 独立输入 <span>草稿 #{session.revision}</span></div>
      <p className="muted">来源只在首次打开时取自当前目录选择；此后的参数与其他工具独立。</p>
      {toolId === "vector.buffer" && <>
        <label className="field-label" htmlFor={id + "-mode"}>缓冲来源</label>
        <select id={id + "-mode"} className="form-control" value={draft.bufferMode} onChange={event => onPatch({bufferMode: event.target.value as "point" | "dataset"})}><option value="point">地图点</option><option value="dataset">目录数据 / DataRef</option></select>
      </>}
      {(toolId !== "vector.buffer" || draft.bufferMode === "dataset") && <DataSourceField label={toolId === "vector.intersection" ? "左侧 / 来源矢量（必填）" : "来源数据（必填）"} value={draft.sourceId} datasets={datasets} onChange={sourceId => onPatch({sourceId})} />}
      {toolId === "vector.buffer" && <>
        {draft.bufferMode === "point" ? <>
          <div className="context-line"><span>中心点（必填）</span><strong>{coordinateText(draft.point)}</strong></div>
          <div className="panel-actions"><button onClick={onPick}><MousePointer2 size={14} />在地图上选点</button><button disabled={!draft.point} onClick={() => onPatch({point: null})}>清除点</button></div>
        </> : <label className="layer-line"><input type="checkbox" checked={draft.dissolve} onChange={event => onPatch({dissolve: event.target.checked})} /><span>融合缓冲面 / dissolve</span></label>}
        <div className="section-label spaced">02 / 缓冲参数</div>
        <label className="field-label" htmlFor={id + "-distance"}>距离（必填）</label>
        <div className="distance-control"><input id={id + "-distance"} type="number" step="any" min="0.001" value={draft.distance} onChange={event => onPatch({distance: event.target.value})} /><select aria-label="距离单位" value={draft.unit} onChange={event => onPatch({unit: event.target.value as "km" | "m"})}><option value="km">千米</option><option value="m">米</option></select></div>
        <p className="muted">最大 100 km；数据模式最多 1000 条来源。计算使用米制投影；来源须位于同一 UTM 分带与半球，纬度 -80—84°、跨度 ≤ 5°。实际 CRS 与来源保存在成果元信息中。</p>
      </>}
      {toolId === "vector.query" && <>
        <div className="section-label spaced">02 / 查询条件</div>
        <QueryFields form={draft.query} dataset={source} onChange={patch => onPatch({query: {...draft.query, ...patch}})} />
        <p className="muted">条件可留空；bbox 须满足西小于东、南小于北。几何边界接触计入；0 条命中为成功成果。属性值按显式类型比较。</p>
      </>}
      {toolId === "vector.intersection" && <>
        <DataSourceField label="右侧 / 面掩膜（必填）" value={draft.maskId} datasets={datasets} onChange={maskId => onPatch({maskId})} mask />
        <p className="muted">以合并的 Polygon / MultiPolygon 面掩膜裁剪来源；空掩膜合法。保留源属性、实际点线面与混合维结果，边界接触计入。</p>
      </>}
      {toolId === "data.describe" && <p className="muted">读取目录数据的要素数、几何、字段类型、范围与内容版本。成果是 JSON 摘要，可查看或导出。</p>}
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
