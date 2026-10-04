import { RasterDetails,MapDetails } from "./RasterDetails";
import { SourceMetadata } from "./SourceMetadata";
import { useId } from "react";
import {
  Download,
  LocateFixed,
  MousePointer2,
  RotateCcw,
  X,
} from "lucide-react";
import type {
  Artifact,
  DatasetDescriptor,
  FeatureCollection,
  Run,
} from "../types";
import { coordinateText, mapArtifact } from "../types";
import { decodeQueryField, encodeQueryField, type QueryForm } from "../lib/workflow";
import type { useGeoWorkspace } from "../hooks/useGeoWorkspace";
export { HelpPanel } from "./HelpPanel";
type Workspace = ReturnType<typeof useGeoWorkspace>;
const text = (value: unknown) =>
  typeof value === "object" ? JSON.stringify(value) : String(value ?? "");
function DatasetSelect({ workspace }: { workspace: Workspace }) {
  const selectId = useId();
  return (
    <>
      <label className="field-label" htmlFor={selectId}>
        当前数据
      </label>
      <select
        id={selectId}
        className="form-control"
        value={workspace.datasetId}
        onChange={(event) => void workspace.selectDataset(event.target.value)}
      >
        <option value="">未选择数据</option>
        {workspace.datasets.map((dataset) => (
          <option key={dataset.id} value={dataset.id}>
            {dataset.name} · {dataset.feature_count} 条
          </option>
        ))}
      </select>
      {workspace.dataBusy && (
        <p className="muted" role="status">
          正在读取 / 导入数据…
        </p>
      )}
      {workspace.dataError && (
        <p className="message error" role="alert">
          {workspace.dataError}
        </p>
      )}
    </>
  );
}
function Descriptor({ dataset }: { dataset: Omit<DatasetDescriptor, "id" | "created_at"> & Partial<Pick<DatasetDescriptor, "id" | "created_at">> }) {
  return (
    <>
    <SourceMetadata source={dataset.source} />
    <table className="data-table">
      <tbody>
        {Object.entries({
          名称: dataset.name,
          ID: dataset.id,
          版本: dataset.version,
          要素数: dataset.feature_count,
          几何: dataset.geometry_types.join(", ") || "—",
          范围: dataset.bbox,
          字节: dataset.byte_size,
          创建时间: dataset.created_at,
        }).map(([name, value]) => (
          <tr key={name}>
            <th>{name}</th>
            <td>{text(value) || "—"}</td>
          </tr>
        ))}
        <tr>
          <th>字段 / 类型</th>
          <td>
            {dataset.fields.length
              ? dataset.fields.map((field) => (
                  <div key={field.name}>
                    {field.name === "" ? "（空字符串字段名）" : field.name} /{" "}
                    {field.type}
                  </div>
                ))
              : "无属性字段"}
          </td>
        </tr>
      </tbody>
    </table>
    </>
  );
}
export function ResourcePanel({
  mode,
  workspace,
  showPoint,
  showBuffer,
  showInput,
  setShowPoint,
  setShowBuffer,
  setShowInput,
  onImportFile,
  onOnlineSources,
  onSelectMode,
  onFocusPoint,
  onFocusResult,
  onFocusInput,
  onOpenResults,
  onOpenInput,
}: {
  mode: "browser" | "layers" | "results";
  workspace: Workspace;
  showPoint: boolean;
  showBuffer: boolean;
  showInput: boolean;
  setShowPoint: (value: boolean) => void;
  setShowBuffer: (value: boolean) => void;
  setShowInput: (value: boolean) => void;
  onImportFile: () => void;
  onOnlineSources: () => void;
  onSelectMode: () => void;
  onFocusPoint: () => void;
  onFocusResult: () => void;
  onFocusInput: () => void;
  onOpenResults: () => void;
  onOpenInput: () => void;
}) {
  if (mode === "browser")
    return (
      <div className="panel-stack">
        <div className="section-label">
          数据目录 <span>{workspace.datasets.length}</span>
        </div>
        <div className="panel-actions">
          <button onClick={onOnlineSources}>在线数据源</button>
          <button onClick={onImportFile} disabled={workspace.dataBusy}>
            导入 GeoJSON
          </button>
          <button
            onClick={() => void workspace.loadSample()}
            disabled={workspace.dataBusy}
          >
            加载合成样例
          </button>
          <button onClick={() => void workspace.refreshCatalog()}>
            <RotateCcw size={14} />
            刷新目录
          </button>
        </div>
        <p className="muted">
          WGS84 · 5 MiB / 10000
          条以内。合成样例用于功能演示，非真实设施或研究证据。
        </p>
        <DatasetSelect workspace={workspace} />
        {workspace.dataset && (
          <>
            <Descriptor dataset={workspace.dataset} />
            <div className="panel-actions">
              <button onClick={onOpenInput}>源数据属性</button>
              <button onClick={onFocusInput}>定位数据</button>
              <button onClick={workspace.downloadInput}>导出全部</button>
            </div>
          </>
        )}
        <div className="section-label spaced">底图</div>
        <div className="tree-row">
          OpenStreetMap <small>在线瓦片</small>
        </div>
        <div className="section-label spaced">
          注册工具 <span>{workspace.tools.length}</span>
        </div>
        {workspace.tools.map((tool) => (
          <div className="tool-row" key={tool.id}>
            <code>{tool.id}</code>
            <span>{tool.description || tool.name}</span>
          </div>
        ))}
        {!workspace.tools.length && (
          <p className="muted">
            {workspace.service === "offline"
              ? "服务未连接。"
              : "正在读取工具列表。"}
          </p>
        )}
        <div className="panel-actions">
          <button onClick={onSelectMode}>
            <MousePointer2 size={14} />
            地图选点
          </button>
          <button onClick={() => void workspace.refreshService()}>重连</button>
        </div>
      </div>
    );
  if (mode === "layers")
    return (
      <div className="panel-stack">
        <div className="section-label">地图图层</div>
        <div className="layer-line">
          <span className="layer-swatch base" />
          <span>
            OpenStreetMap<small>栅格底图</small>
          </span>
          <span className="layer-tag">可见</span>
        </div>
        {workspace.inputData && (
          <div className="layer-line">
            <input
              aria-label="显示源数据"
              type="checkbox"
              checked={showInput}
              onChange={(event) => setShowInput(event.target.checked)}
            />
            <span>
              {workspace.dataset?.name}
              <small>
                源数据 · {workspace.inputData.features.length} 条 · 蓝色
              </small>
            </span>
            <button
              className="inline-icon"
              aria-label="定位源数据"
              onClick={onFocusInput}
            >
              <LocateFixed size={15} />
            </button>
          </div>
        )}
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
        {mapArtifact(workspace.artifact) && (
          <div className="layer-line">
            <input
              aria-label="显示分析成果"
              type="checkbox"
              checked={showBuffer}
              onChange={(event) => setShowBuffer(event.target.checked)}
            />
            <span>
              分析成果
              <small>
                {workspace.artifact?.type === "FeatureCollection"
                  ? "几何成果 · " + workspace.artifact.features.length + " 条"
                  : workspace.artifact?.type === "Feature" ? workspace.artifact.geometry?.type : "—"}{" "}
                · 琥珀色
              </small>
            </span>
            <button
              className="inline-icon"
              aria-label="定位分析成果"
              onClick={onFocusResult}
            >
              <LocateFixed size={15} />
            </button>
          </div>
        )}
        {workspace.artifact?.type === "DatasetSummary" && (
          <p className="muted">
            DatasetSummary 是数据摘要，可在成果与属性区查看。
          </p>
        )}
        <div className="panel-actions">
          <button onClick={onImportFile}>导入 GeoJSON</button>
          {workspace.inputData && (
            <button onClick={onOpenInput}>源数据属性</button>
          )}
        </div>
      </div>
    );
  return (
    <ResultsPanel
      workspace={workspace}
      onFocus={onFocusResult}
      onOpenDetails={onOpenResults}
    />
  );
}
export function QueryFields({ form, dataset, onChange }: {
  form: QueryForm;
  dataset: DatasetDescriptor | null | undefined;
  onChange: (patch: Partial<QueryForm>) => void;
}) {
  const prefix = useId();
  const fieldChange = (field: string | null) => {
    const type = dataset?.fields.find(item => item.name === field)?.type;
    onChange({ field, value: "", valueType: type === "number" || type === "boolean" || type === "null" ? type : "string" });
  };
  return <>
    <label className="field-label" htmlFor={prefix + "-bbox"}>bbox（西,南,东,北；可留空）</label>
    <input id={prefix + "-bbox"} className="form-control" placeholder="114.14,22.30,114.19,22.34" value={form.bbox} onChange={event => onChange({bbox: event.target.value})} />
    <label className="field-label" htmlFor={prefix + "-field"}>属性字段</label>
    <select id={prefix + "-field"} className="form-control" value={encodeQueryField(form.field)} onChange={event => fieldChange(decodeQueryField(event.target.value))}>
      <option value="">不筛选属性</option>
      {form.field !== null && !dataset?.fields.some(field => field.name === form.field) &&
        <option value={encodeQueryField(form.field)}>{form.field || "（空字符串字段名）"}（数据未含此字段）</option>}
      {dataset?.fields.map(field => <option key={field.name} value={encodeQueryField(field.name)}>{field.name === "" ? "（空字符串字段名）" : field.name} / {field.type}</option>)}
    </select>
    {form.field !== null && <>
      <label className="field-label" htmlFor={prefix + "-operator"}>运算符</label>
      <select id={prefix + "-operator"} className="form-control" value={form.operator} onChange={event => onChange({operator: event.target.value as QueryForm["operator"]})}>
        <option value="eq">eq / 类型一致的等于</option><option value="contains">contains / 字符串包含</option><option value="gte">gte / 大于等于</option><option value="lte">lte / 小于等于</option>
      </select>
      <label className="field-label" htmlFor={prefix + "-type"}>比较值类型</label>
      <select id={prefix + "-type"} className="form-control" value={form.valueType} onChange={event => onChange({valueType: event.target.value as QueryForm["valueType"], value: ""})}>
        <option value="string">string / 字符串</option><option value="number">number / 数值</option><option value="boolean">boolean / 布尔</option><option value="null">null / 空值</option>
      </select>
      <label className="field-label" htmlFor={prefix + "-value"}>比较值{form.valueType === "null" ? "（null）" : ""}</label>
      {form.valueType === "boolean" ?
        <select id={prefix + "-value"} className="form-control" value={form.value} onChange={event => onChange({value: event.target.value})}><option value="">选择布尔值</option><option value="true">true</option><option value="false">false</option></select> :
        <input id={prefix + "-value"} className="form-control" disabled={form.valueType === "null"} type={form.valueType === "number" ? "number" : "text"} step="any" value={form.value} onChange={event => onChange({value: event.target.value})} />}
    </>}
  </>;
}
export function ResultsPanel({
  workspace,
  onFocus,
  onOpenDetails,
}: {
  workspace: Workspace;
  onFocus: () => void;
  onOpenDetails: () => void;
}) {
  const { artifact, run } = workspace;
  if (!artifact || !run)
    return (
      <div className="panel-stack">
        <div className="section-label">当前查看成果</div>
        <p className="muted">暂无选定成果。从处理菜单打开工具、显式运行后查看成果。</p>
      </div>
    );
  const geographic = mapArtifact(artifact);
  return (
    <div className="panel-stack">
      <div className="section-label">
        当前查看成果 <span>成功</span>
      </div>
      <div className="result-entry">
        <strong>
          {artifact.type === 'RasterResult' ? '栅格成果 / '+artifact.raster.name : artifact.type === 'MapLayout' ? '专题图 / SVG' : artifact.type === "DatasetSummary"
            ? "数据摘要 / JSON"
            : artifact.type === "FeatureCollection"
              ? "几何成果 / " + artifact.features.length + " 条"
              : "几何成果 / " + artifact.geometry?.type}
        </strong>
        <dl className="result-metadata">
          <dt>任务 ID</dt>
          <dd>{run.id}</dd>
          <dt>工具</dt>
          <dd>{run.tool_id}</dd>
          <dt>产物 ID</dt>
          <dd>{run.artifact_id}</dd>
        </dl>
      </div>
      <div className="panel-actions">
        {geographic && (
          <button onClick={onFocus}>
            <LocateFixed size={14} />
            定位
          </button>
        )}
        <button onClick={workspace.download}>
          <Download size={14} />
          {artifact.type === 'RasterResult' ? 'GeoTIFF' : artifact.type === 'MapLayout' ? 'SVG' : artifact.type === 'DatasetSummary' ? 'JSON' : '完整 GeoJSON'}
        </button>
      </div>
      <button className="wide-button secondary" onClick={onOpenDetails}>
        查看成果属性与摘要
      </button>
    </div>
  );
}
export function InspectPanel({
  artifact,
  run,
}: {
  artifact: Artifact | null;
  run: Run | null;
}) {
  return (
    <div className="panel-stack">
      <div className="section-label">成果检查</div>
      {artifact && run ? (
        <>
          <div className="context-line">
            <span>任务</span>
            <code>{run.id}</code>
          </div>
          <div className="context-line">
            <span>工具</span>
            <code>{run.tool_id}</code>
          </div>
          {artifact.type === 'RasterResult' ? <RasterDetails artifact={artifact}/> : artifact.type === 'MapLayout' ? <MapDetails artifact={artifact}/> : artifact.type === "DatasetSummary" ? (
            <SummaryDetails artifact={artifact} />
          ) : artifact.type === "FeatureCollection" ? (
            <>
              <p className="muted">
                命中 {artifact.features.length} /{" "}
                {artifact.metadata?.total_count ?? "—"} 条
              </p>
              <pre className="json-detail">
                {JSON.stringify(artifact.metadata, null, 2)}
              </pre>
            </>
          ) : (
            <pre className="json-detail">
              {JSON.stringify(artifact.properties, null, 2)}
            </pre>
          )}
        </>
      ) : (
        <p className="muted">暂无成果。</p>
      )}
    </div>
  );
}
function SummaryDetails({artifact}: {artifact: Extract<Artifact, {type: "DatasetSummary"}>}) {
  return <>{artifact.dataset ? <Descriptor dataset={artifact.dataset} /> : artifact.summary ? <Descriptor dataset={artifact.summary} /> : <p className="muted">摘要缺少描述信息。</p>}
    {artifact.source && <p className="muted">来源：{JSON.stringify(artifact.source)}</p>}</>;
}
function AttributeTable({ data }: { data: FeatureCollection }) {
  const fields = Array.from(
    new Set(
      data.features.flatMap((feature) => Object.keys(feature.properties || {})),
    ),
  );
  return (
    <>
      <p className="muted">
        总计 {data.features.length} 条 · 仅显示前{" "}
        {Math.min(200, data.features.length)} 条（上限 200） · 导出包含完整数据
      </p>
      {!data.features.length ? (
        <p className="message" role="status">
          0 条要素。空成果仍为成功；地图不定位虚构范围。
        </p>
      ) : (
        <table className="data-table attribute-table">
          <thead>
            <tr>
              <th>Feature ID</th>
              <th>几何</th>
              {fields.map((field) => (
                <th key={field}>{field}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.features.slice(0, 200).map((feature, index) => (
              <tr key={index}>
                <td>{feature.id ?? "—"}</td>
                <td>{feature.geometry?.type ?? "—"}</td>
                {fields.map((field) => (
                  <td key={field}>
                    {Object.prototype.hasOwnProperty.call(
                      feature.properties || {},
                      field,
                    )
                      ? text(feature.properties?.[field])
                      : "—"}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
export function BottomPanel({
  tab,
  setTab,
  workspace,
  onClose,
  onFocus,
  onFocusInput,
}: {
  tab: "properties" | "logs";
  setTab: (tab: "properties" | "logs") => void;
  workspace: Workspace;
  onClose: () => void;
  onFocus: () => void;
  onFocusInput: () => void;
}) {
  const isInput = workspace.attributeView === "input",
    artifact = workspace.artifact;
  const activeData = isInput ? workspace.inputData : artifact;
  const geographic = activeData && (activeData.type === 'Feature' || activeData.type === 'FeatureCollection' || activeData.type === 'RasterResult');
  const collection =
    activeData?.type === "Feature"
      ? { type: "FeatureCollection" as const, features: [activeData] }
      : activeData?.type === "FeatureCollection"
        ? activeData
        : null;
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
          {tab === "properties" && (
            <>
              <select
                aria-label="属性数据来源"
                value={workspace.attributeView}
                onChange={(event) =>
                  workspace.setAttributeView(
                    event.target.value as "input" | "result",
                  )
                }
              >
                <option value="input">源数据</option>
                <option value="result">分析成果</option>
              </select>
              {geographic && (
                <button onClick={isInput ? onFocusInput : onFocus}>
                  <LocateFixed size={14} />
                  定位
                </button>
              )}
              {activeData && (
                <button
                  onClick={
                    isInput ? workspace.downloadInput : workspace.download
                  }
                >
                  <Download size={14} />
                  {activeData.type === "DatasetSummary" ? "JSON" : "导出全部"}
                </button>
              )}
            </>
          )}
          <button aria-label="关闭底部面板" onClick={onClose}>
            <X size={16} />
          </button>
        </div>
      </div>
      <div className="bottom-content">
        {tab === "properties" ? (
          activeData ? (
            <>
              {activeData.type === 'RasterResult' ? <RasterDetails artifact={activeData}/> : activeData.type === 'MapLayout' ? <MapDetails artifact={activeData}/> : activeData.type === "DatasetSummary" ? (
                <SummaryDetails artifact={activeData} />
              ) : (
                collection && <AttributeTable data={collection} />
              )}{" "}
              {!isInput && artifact?.type === "FeatureCollection" && (
                <p className="muted">
                  成果元信息：{JSON.stringify(artifact.metadata)}
                </p>
              )}
            </>
          ) : (
            <p className="muted">
              暂无
              {isInput ? "源数据，请从浏览器导入或选择数据。" : "分析成果。"}
            </p>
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
