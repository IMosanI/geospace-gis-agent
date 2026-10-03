import { useEffect, useId, useState } from "react";
import { api, type ModuleStatus } from "../lib/api";
import type { Tool } from "../types";
import type { ToolId } from "../lib/toolSessions";
import { webTool } from "../modules/webTools";
import { TOOL_TITLES } from "../modules/registry";

export function ToolboxPanel({tools, onOpen}: {tools: Tool[]; onOpen: (id: ToolId) => void}) {
  const id = useId();
  const [search, setSearch] = useState("");
  const [modules, setModules] = useState<ModuleStatus[]>([]);
  const [moduleError, setModuleError] = useState("");
  useEffect(() => {
    let current = true;
    setModuleError("");
    api.modules().then(result => {
      if (current) {setModules(result.modules); setModuleError("");}
    }).catch(() => {
      if (current) {setModules([]); setModuleError("模块状态暂不可用；工具注册列表仍可查看。");}
    });
    return () => {current = false;};
  }, [tools]);
  const matches = tools.filter(tool =>
    (tool.id + tool.name + (tool.description || "") + (TOOL_TITLES[tool.id] || "")).toLowerCase().includes(search.toLowerCase()));
  return <div className="panel-stack toolbox-panel">
    <label className="field-label" htmlFor={id}>搜索已注册工具</label>
    <input id={id} className="form-control" value={search} onChange={event => setSearch(event.target.value)} placeholder="buffer / 查询 / 相交 / 摘要" />
    <details className="toolbox-modules">
      <summary>后端模块 / {modules.length} · 只读状态</summary>
      <p className="muted">模块启用状态由服务启动配置控制。</p>
      {modules.map(module => <div className="module-row" key={module.id}>
        <strong>{module.name} · {module.enabled ? "已启用" : "已禁用"}</strong>
        <p className="muted"><code>{module.id}</code> · {module.version}<br />工具：{module.tool_ids.join(" / ") || "无"}<br />依赖：{module.dependencies.join(" / ") || "无"}</p>
      </div>)}
      {moduleError && <p className="message">{moduleError}</p>}
    </details>
    <p className="muted">{matches.length} 项已注册工具 · 双击条目或点击打开。每种工具保留一个独立草稿窗口。</p>
    {matches.map(tool => {
      const contribution = webTool(tool.id);
      return <div className="toolbox-entry" key={tool.id} onDoubleClick={() => {if (contribution) onOpen(tool.id);}}>
        <div className="section-label">{TOOL_TITLES[tool.id] || tool.name}<span>{contribution?.category || "服务扩展"}</span></div>
        <code>{tool.id}</code><p className="muted">{tool.description || tool.name}</p>
        {!contribution && <p className="message">后端已注册；此 Web 客户端尚无兼容参数表单。</p>}
        <button className="wide-button secondary" disabled={!contribution} onClick={() => onOpen(tool.id)}>打开工具</button>
      </div>;
    })}
    {!matches.length && <p className="message">未找到匹配的已注册工具。</p>}
  </div>;
}
