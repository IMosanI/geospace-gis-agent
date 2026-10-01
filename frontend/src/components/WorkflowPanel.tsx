import { useEffect, useId, useRef, useState } from "react";
import { Play, RotateCcw } from "lucide-react";
import { QueryFields } from "./Panels";
import { DEFAULT_QUERY, buildWorkflow, type QueryForm } from "../lib/workflow";
import type { Artifact, DatasetDescriptor } from "../types";
import type { useGeoWorkspace } from "../hooks/useGeoWorkspace";

type Workspace = ReturnType<typeof useGeoWorkspace>;
function SelectData({ label, datasets, value, onChange }: {
  label: string;
  datasets: DatasetDescriptor[];
  value: string;
  onChange: (id: string) => void;
}) {
  const id = useId();
  return <>
    <label className="field-label" htmlFor={id}>{label}</label>
    <select id={id} className="form-control" value={value} onChange={event => onChange(event.target.value)}>
      <option value="">选择数据</option>
      {datasets.map(dataset => <option key={dataset.id} value={dataset.id}>{dataset.name} · {dataset.feature_count} 条</option>)}
    </select>
  </>;
}
function queryText(form: QueryForm): string {
  const attribute = form.field === null ? "全部属性" : JSON.stringify(form.field) + " " + form.operator + " " + (form.valueType === "null" ? "null" : JSON.stringify(form.value)) + " / " + form.valueType;
  return attribute + (form.bbox.trim() ? " · bbox " + form.bbox : "");
}
export function WorkflowPanel({workspace, onRun, onResult}: {
  workspace: Workspace;
  onRun: () => void;
  onResult: (artifact: Artifact) => void;
}) {
  const id = useId();
  const form = workspace.workflowForm;
  const source = workspace.datasets.find(dataset => dataset.id === form.sourceId);
  const target = workspace.datasets.find(dataset => dataset.id === form.targetId);
  const record = workspace.workflow;
  const [draftOpen, setDraftOpen] = useState(!record);
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    setDraftOpen(!record);
    // Bring the returned record into view after the long form collapses.
    if (record && panel.current) panel.current.scrollTop = 0;
  }, [record?.id]);
  let template: string;
  try { template = JSON.stringify(buildWorkflow(form), null, 2); }
  catch (cause) { template = cause instanceof Error ? cause.message : "请完善模板参数"; }
  const select = (side: "source" | "target", datasetId: string) => {
    workspace.setWorkflowForm(side === "source" ? {sourceId: datasetId, sourceQuery: {...DEFAULT_QUERY}} : {targetId: datasetId, targetQuery: {...DEFAULT_QUERY}});
  };
  return <div className="analysis-layout">
    <div ref={panel} className="panel-stack analysis-panel">
      <details className="workflow-draft" open={draftOpen} onToggle={event => setDraftOpen(event.currentTarget.open)}>
      <summary className="section-label">01 / 待执行模板<span>{draftOpen ? "− 收起" : "+ 展开"}</span></summary>
      <div className="workflow-draft-fields">
      <p className="muted">显式表单构建受约束任务图。修改任一输入即清除旧执行结果；每次运行生成服务端保存记录。</p>
      <label className="field-label" htmlFor={id + "-name"}>流程名称</label>
      <input id={id + "-name"} className="form-control" value={form.name} onChange={event => workspace.setWorkflowForm({name: event.target.value})} />
      <div className="panel-actions">
        <button disabled={!workspace.datasetId || workspace.dataBusy} onClick={workspace.useWorkflowSample}>当前数据套用演示条件</button>
      </div>
      <p className="muted">仅合成设施样例：school 2 条 → 3 km 融合缓冲 → hospital 3 条 → 预计 2 条。非真实研究数据。</p>
      <div className="section-label spaced">来源筛选 / source_filter</div>
      <SelectData label="来源数据" datasets={workspace.datasets} value={form.sourceId} onChange={value => select("source", value)} />
      <QueryFields form={form.sourceQuery} dataset={source} onChange={patch => workspace.setWorkflowQuery("source", patch)} />
      <div className="section-label spaced">目标筛选 / target_filter</div>
      <SelectData label="目标数据" datasets={workspace.datasets} value={form.targetId} onChange={value => select("target", value)} />
      <QueryFields form={form.targetQuery} dataset={target} onChange={patch => workspace.setWorkflowQuery("target", patch)} />
      <div className="section-label spaced">来源缓冲 / buffer</div>
      <label className="field-label" htmlFor={id + "-distance"}>缓冲距离</label>
      <div className="distance-control">
        <input id={id + "-distance"} type="number" min="0.001" step="any" value={form.distance} onChange={event => workspace.setWorkflowForm({distance: event.target.value})} />
        <select aria-label="流程距离单位" value={form.unit} onChange={event => workspace.setWorkflowForm({unit: event.target.value as "km" | "m"})}><option value="km">千米</option><option value="m">米</option></select>
      </div>
      <label className="layer-line"><input type="checkbox" checked={form.dissolve} onChange={event => workspace.setWorkflowForm({dissolve: event.target.checked})} /><span>融合缓冲面 / dissolve</span></label>
      <p className="muted">最大 100 km、最多 1000 条缓冲来源；数据须处于同一 UTM 分带/半球，纬度 -80—84°，跨度 ≤ 5°。空源与零命中可成功；最终产物为真实裁剪后的目标几何。</p>
      <details>
        <summary>当前模板依赖与参数</summary>
        <div className="tool-row"><code>source_filter → buffer → overlay</code><span>{source?.name || "未选来源"} / {queryText(form.sourceQuery)}</span><span>{form.distance} {form.unit} / dissolve={String(form.dissolve)}</span></div>
        <div className="tool-row"><code>target_filter → overlay.left</code><span>{target?.name || "未选目标"} / {queryText(form.targetQuery)}</span><span>overlay.right ← buffer · 输出 overlay</span></div>
        <pre className="json-detail">{template}</pre>
      </details>
      </div>
      </details>
      <div className="section-label spaced">02 / 已保存流程</div>
      <label className="field-label" htmlFor={id + "-history"}>服务端最近 20 项（刷新后可查看）</label>
      <select id={id + "-history"} className="form-control" value={record?.id || ""} onChange={event => void workspace.selectWorkflow(event.target.value, onResult)}>
        <option value="">选择保存记录</option>
        {record && !workspace.workflows.some(item => item.id === record.id) && <option value={record.id}>{record.name} · {record.status} · {record.id}</option>}
        {workspace.workflows.map(item => <option key={item.id} value={item.id}>{item.name} · {item.status} · {item.id}</option>)}
      </select>
      <div className="panel-actions"><button disabled={workspace.historyBusy} onClick={() => void workspace.refreshWorkflows()}><RotateCcw size={14} />{workspace.historyBusy ? "读取保存记录…" : "刷新记录"}</button>
        {record && <button disabled={workspace.workflowBusy} onClick={() => void workspace.selectWorkflow(record.id, onResult)}>重读当前状态</button>}
      </div>
      {workspace.historyError && <p className="message error" role="alert">{workspace.historyError}</p>}
      {record && <>
        <p className={"message " + (record.status === "failed" ? "error" : "")} role="status">{record.name} · {record.status}<br />{record.id}</p>
        <p className="muted">创建：{record.created_at}<br />执行顺序：{record.execution_order.join(" → ") || "未执行"}<br />最终产物：{record.final_artifact_id || "—"}</p>
        <p className="muted">下列步骤和产物来自此保存记录。上方可展开待执行模板；查看记录不会自动续跑。</p>
        {record.nodes.map(step => <div key={step.id} className={"workflow-step" + (workspace.selectedStep === step.id ? " active" : "")}>
          <div className="section-label">{step.id}<span>{step.status}</span></div>
          <code>{step.tool_id}</code>
          <p className="muted">运行：{step.run_id || "—"}<br />产物：{step.artifact_id || "—"}</p>
          {step.error && <p className="message error">{step.error}</p>}
          <button className="wide-button secondary" disabled={step.status !== "succeeded" || !step.artifact_id || !step.run_id} onClick={() => void workspace.loadWorkflowStep(record, step, onResult)}>
            {workspace.stepBusy && workspace.selectedStep === step.id ? "读取实际产物…" : "查看步骤产物 / 地图与属性"}
          </button>
        </div>)}
        {record.error && <p className="message error" role="alert">{record.error}</p>}
        <details><summary>保存的任务图与参数</summary><pre className="json-detail">{JSON.stringify(record.graph, null, 2)}</pre></details>
      </>}
    </div>
    <div className="analysis-footer">
      <div className="analysis-feedback">
        {workspace.workflowError && <p className="message error" role="alert">{workspace.workflowError}</p>}
        {workspace.workflowBusy && <p className="message" role="status">等待同步请求返回。逐步状态将在服务响应后显示。</p>}
      </div>
      <button className="wide-button primary" onClick={onRun} disabled={workspace.workflowBusy || workspace.stepBusy || workspace.busy || workspace.dataBusy || workspace.service !== "online"}>
        <Play size={15} />{workspace.workflowBusy ? "流程请求中…" : "运行四步流程"}
      </button>
    </div>
  </div>;
}
