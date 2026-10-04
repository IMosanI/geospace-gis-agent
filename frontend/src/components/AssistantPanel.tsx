import { api } from "../lib/api";
import type { RasterDescriptor } from "../types";
import { useId,useEffect,useState } from "react";
import type { useGeoWorkspace } from "../hooks/useGeoWorkspace";
import { DataSourceField } from "./ToolForms";
export function AssistantPanel({workspace, onChosen}: {workspace: ReturnType<typeof useGeoWorkspace>; onChosen: (id: string) => void}) {
  const id = useId();
  const [rasters,setRasters]=useState<RasterDescriptor[]>([]);useEffect(()=>{let active=true;api.rasters().then(result=>{if(active)setRasters(result.rasters)});return()=>{active=false}},[workspace.decisionRasterId]);
  return <div className="panel-stack assistant-panel">
    <div className="section-label">Jev / 工具建议</div>
    <DataSourceField label="识别来源（可选）" value={workspace.decisionSourceId} datasets={workspace.datasets} onChange={workspace.setDecisionSourceId} />
    <DataSourceField label="第二输入 / 面掩膜（可选）" value={workspace.maskId} datasets={workspace.datasets} onChange={workspace.setMaskId} mask />
    <label className="field-label" htmlFor={id+"raster"}>栅格上下文（可选）</label><select id={id+"raster"} className="form-control" value={workspace.decisionRasterId} onChange={event=>workspace.setDecisionRasterId(event.target.value)}><option value="">未选择栅格</option>{rasters.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select>
    <label className="field-label" htmlFor={id}>任务描述</label><textarea id={id} rows={5} value={workspace.prompt} onChange={event => workspace.setPrompt(event.target.value)} placeholder="例如：查询医院设施；查看字段；生成缓冲区" />
    <p className="muted">任务文字与所选数据的简短元信息会发送至 TypeSafe。完整要素与属性不发送。建议只打开工具窗口，计算需显式运行。</p>
    <button className="wide-button secondary" disabled={!workspace.jevConfigured || workspace.decisionBusy} onClick={() => void workspace.identify(onChosen)}>{workspace.decisionBusy ? "Jev 识别中…" : workspace.jevConfigured ? "Jev 识别工具" : "Jev 未配置"}</button>
    {workspace.decisionError && <p className="message error" role="alert">{workspace.decisionError}</p>}
    {workspace.decision && <div className="decision-line"><p>{workspace.decision.choice === "unsupported" ? "当前注册工具不支持该描述" : "建议 " + workspace.decision.choice + " / 已打开参数窗，等待显式运行"}</p><details><summary>识别详情</summary><dl><dt>模型</dt><dd>{workspace.decision.model}</dd><dt>置信度</dt><dd>{Math.round(workspace.decision.confidence * 100)}%</dd><dt>范围</dt><dd>{workspace.decision.decision_scope}</dd></dl><p className="muted">置信度描述候选分布，不代表计算成功率。</p></details></div>}
  </div>;
}
