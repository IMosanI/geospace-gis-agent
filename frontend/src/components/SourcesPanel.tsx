import { useId } from "react";
import { SOURCE_ADAPTERS, getSourceAdapter, sourceKindName } from "../lib/sourceAdapters";
import type { SourceKind } from "../types";
import type { useSources } from "../hooks/useSources";

export function SourcesPanel({ controller, service }: {
  controller: ReturnType<typeof useSources>; service: string;
}) {
  const id = useId(), { state, patch } = controller, { draft } = state;
  const source = state.sources.find(item => item.id === state.selectedId);
  const collection = source?.collections.find(item => item.id === draft.collectionId);
  const adapter = getSourceAdapter(draft.kind);
  const unavailable = service !== "online";
  return <div className="sources-layout">
    <div className="sources-columns">
      <section className="panel-stack sources-connection">
        <div className="section-label">01 / 发现与保存连接</div>
        <p className="muted">{adapter?.discoveryInstructions}</p>
        <div className="panel-actions">
          {[...SOURCE_ADAPTERS.values()].map(item => <button key={item.kind} onClick={() => controller.preset(item.kind)}>{item.presetLabel}</button>)}
        </div>
        <label className="field-label" htmlFor={id + "-kind"}>连接类型</label>
        <select id={id + "-kind"} className="form-control" value={draft.kind} onChange={event => patch({ kind: event.target.value as SourceKind })}>
          {[...SOURCE_ADAPTERS.values()].map(item => <option key={item.kind} value={item.kind}>{item.name}</option>)}
        </select>
        <label className="field-label" htmlFor={id + "-name"}>连接名</label>
        <input id={id + "-name"} className="form-control" maxLength={200} value={draft.name} onChange={event => patch({ name: event.target.value })} placeholder="为连接命名" />
        <label className="field-label" htmlFor={id + "-endpoint"}>服务根 URL</label>
        <input id={id + "-endpoint"} className="form-control" type="url" maxLength={2048} value={draft.endpoint} onChange={event => patch({ endpoint: event.target.value })} placeholder={adapter?.endpointPlaceholder} />
        <button className="wide-button secondary" onClick={() => void controller.discover()} disabled={!!state.busy || unavailable}>
          {state.busy === "discover" ? "正在发现…" : "发现集合 / 保存连接"}
        </button>
        <div className="section-label spaced">已保存连接 <span>{state.sources.length}</span></div>
        <label className="field-label" htmlFor={id + "-saved"}>选择保存连接</label>
        <select id={id + "-saved"} className="form-control" value={state.selectedId} onChange={event => controller.select(event.target.value)}>
          <option value="">请选择 / 先发现连接</option>
          {state.sources.map(item => <option key={item.id} value={item.id}>{item.name} · {sourceKindName(item.kind, true)}</option>)}
        </select>
        <button className="wide-button secondary" onClick={() => void controller.refresh()} disabled={state.catalogBusy || unavailable}>{state.catalogBusy ? "读取连接中…" : "刷新已保存连接"}</button>
        {state.catalogError && <p className="message error" role="alert">连接列表：{state.catalogError}</p>}
        {source && <p className="source-metadata">创建于 {source.created_at}<br /><code>{source.id}</code></p>}
      </section>
      <section className="panel-stack sources-import">
        <div className="section-label">02 / 完整查询快照</div>
        <p className="muted">取数后保存为本地目录数据；随后用于摘要、查询、缓冲与流程。旧快照不会随服务变化自动更新。</p>
        <label className="field-label" htmlFor={id + "-collection"}>当前连接的集合 / 图层</label>
        <select id={id + "-collection"} className="form-control" disabled={!source} value={draft.collectionId} onChange={event => patch({ collectionId: event.target.value })}>
          <option value="">请选择集合 / 图层</option>
          {source?.collections.map(item => <option key={item.id} value={item.id}>{item.title} · {item.id}</option>)}
        </select>
        {source?.collections_truncated && <p className="message">发现列表仅显示前 100 个集合 / 图层；服务还含其他集合。</p>}
        {collection && <div className="source-metadata"><strong>{collection.title}</strong><br />{collection.description && <span>{collection.description}<br /></span>}<code>{collection.id}</code>{collection.geometry_type && " · " + collection.geometry_type}{collection.bbox && <><br />WGS84 范围：{collection.bbox.join(", ")}</>}</div>}
        <label className="field-label" htmlFor={id + "-snapshot"}>快照名称</label>
        <input id={id + "-snapshot"} className="form-control" maxLength={200} value={draft.snapshotName} onChange={event => patch({ snapshotName: event.target.value })} placeholder="为本次数据快照命名" />
        <label className="field-label" htmlFor={id + "-bbox"}>查询 bbox（可选 / 西,南,东,北）</label>
        <input id={id + "-bbox"} className="form-control" value={draft.bbox} onChange={event => patch({ bbox: event.target.value })} placeholder="留空使用整个集合；WGS84 经纬度" />
        <label className="field-label" htmlFor={id + "-max"}>完整查询的资源上限 / 要素数</label>
        <input id={id + "-max"} className="form-control" type="number" min={1} max={10000} step={1} value={draft.maxFeatures} onChange={event => patch({ maxFeatures: event.target.value })} />
        <p className="muted">{adapter?.importInstructions}</p>
        <p className="muted">{adapter?.exampleInstructions}</p>
      </section>
    </div>
    <div className="analysis-footer">
      <div className="analysis-feedback" aria-live="polite">
        {unavailable && <p className="message error">服务未连接，请从状态栏重连。</p>}
        {state.error && <p className="message error" role="alert">{state.error}</p>}
        {state.busy && <p className="message" role="status">{state.busy === "import" ? "正在获取并校验完整查询…" : "正在发现集合…"} 切换、关闭或重置会使晚到结果失去当前视图资格；已提交的服务端请求仍会完成，可刷新目录查看。</p>}
        {state.message && <p className="message" role="status">{state.message}</p>}
      </div>
      <button className="wide-button primary" onClick={() => void controller.importSnapshot()} disabled={!!state.busy || unavailable || !source || !collection}>{state.busy === "import" ? "正在保存快照…" : "获取并保存完整快照 / 显示地图与属性"}</button>
    </div>
  </div>;
}
