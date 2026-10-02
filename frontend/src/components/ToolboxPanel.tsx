import { useId, useState } from "react";
import type { Tool } from "../types";
import { TOOL_IDS, type ToolId } from "../lib/toolSessions";
import { TOOL_TITLES } from "./ToolForms";
export function ToolboxPanel({tools, onOpen}: {tools: Tool[]; onOpen: (id: ToolId) => void}) {
  const id = useId(), [search, setSearch] = useState("");
  const matches = tools.filter(tool => TOOL_IDS.includes(tool.id as ToolId) && (tool.id + tool.name + tool.description + TOOL_TITLES[tool.id as ToolId]).toLowerCase().includes(search.toLowerCase()));
  return <div className="panel-stack toolbox-panel">
    <label className="field-label" htmlFor={id}>搜索已注册工具</label><input id={id} className="form-control" value={search} onChange={event => setSearch(event.target.value)} placeholder="buffer / 查询 / 相交 / 摘要" />
    <p className="muted">{matches.length} 项可执行工具 · 双击条目或点击打开。每种工具保留一个独立草稿窗口。</p>
    {matches.map(tool => <div className="toolbox-entry" key={tool.id} onDoubleClick={() => onOpen(tool.id as ToolId)}><div className="section-label">{TOOL_TITLES[tool.id as ToolId]}<span>{tool.id === "data.describe" ? "数据" : "矢量"}</span></div><code>{tool.id}</code><p className="muted">{tool.description || tool.name}</p><button className="wide-button secondary" onClick={() => onOpen(tool.id as ToolId)}>打开工具</button></div>)}
    {!matches.length && <p className="message">未找到匹配的已注册工具。</p>}
  </div>;
}
