import { useId } from "react";
import {
  Download,
  LocateFixed,
  MousePointer2,
  Play,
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
import { decodeQueryField, encodeQueryField, polygonMask, type QueryForm } from "../lib/workflow";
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
function MaskSelect({ workspace }: {workspace: Workspace}) {
  const id = useId();
  return <>
    <label className="field-label" htmlFor={id}>右侧面掩膜 / Jev 第二输入（可选）</label>
    <select id={id} className="form-control" value={workspace.maskId} onChange={event => workspace.setMaskId(event.target.value)}>
      <option value="">未配置面掩膜</option>
      {workspace.datasets.map(dataset => <option key={dataset.id} value={dataset.id} disabled={!polygonMask(dataset)}>{dataset.name} · {dataset.feature_count} 条{polygonMask(dataset) ? "" : "（须为面）"}</option>)}
    </select>
  </>;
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
  const isBuffer = workspace.toolId === "vector.buffer",
    isQuery = workspace.toolId === "vector.query";
  return (
    <div className="analysis-layout">
      <div className="panel-stack analysis-panel">
        <div className="section-label">01 / 工具与数据</div>
        <label className="field-label" htmlFor="active-tool">
          分析工具
        </label>
        <select
          className="form-control"
          id="active-tool"
          value={workspace.toolId}
          onChange={(event) => workspace.setToolId(event.target.value)}
        >
          {!workspace.tools.some((tool) => tool.id === workspace.toolId) && (
            <option value={workspace.toolId}>
              {workspace.toolId}（未连接）
            </option>
          )}
          {workspace.tools.map((tool) => (
            <option key={tool.id} value={tool.id}>
              {tool.name} / {tool.id}
            </option>
          ))}
        </select>
        <DatasetSelect workspace={workspace} />
        <MaskSelect workspace={workspace} />
        {isBuffer ? (
          <>
            <label className="field-label" htmlFor="buffer-mode">缓冲来源</label>
            <select id="buffer-mode" className="form-control" value={workspace.bufferMode} onChange={event => workspace.setBufferMode(event.target.value as "point" | "dataset")}>
              <option value="point">地图中心点</option><option value="dataset">当前数据 / DataRef</option>
            </select>
            {workspace.bufferMode === "point" ? <>
            <div className="context-line">
              <span>中心点</span>
              <strong>{coordinateText(workspace.point)}</strong>
            </div>
            <div className="panel-actions">
              <button onClick={onSelectMode}>
                <MousePointer2 size={14} />
                在地图上选点
              </button>
              {workspace.point && (
                <button onClick={() => workspace.selectPoint(null)}>
                  清除选择
                </button>
              )}
            </div>
            </> : <label className="layer-line"><input type="checkbox" checked={workspace.dissolve} onChange={event => workspace.setDissolve(event.target.checked)} /><span>融合缓冲面 / dissolve</span></label>}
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
            <p className="muted">距离最多 100 km；数据模式最多 1000 条来源。米制投影、来源和融合方式见成果元信息；跨 UTM 分带、半球或过大范围会明确拒绝。</p>
          </>
        ) : isQuery ? (
          <>
            <div className="section-label spaced">02 / 查询条件</div>
            <QueryFields form={workspace.query} dataset={workspace.dataset} onChange={workspace.setQuery} />
            <p className="muted">
              bbox
              范围须满足西小于东、南小于北；使用真实几何相交，边界接触计入。条件可组合；全部留空返回全部要素。0
              条命中是成功结果。
            </p>
          </>
        ) : workspace.toolId === "vector.intersection" ? (
          <>
            <div className="section-label spaced">02 / 面掩膜叠加</div>
            <p className="muted">当前数据作为 left，右侧面掩膜作为 right。保留实际裁剪后的点、线、面与源属性；边界接触计入，空输入可成功返回 0 条。</p>
          </>
        ) : (
          <>
            <div className="section-label spaced">02 / 数据摘要</div>
            <p className="muted">
              读取选定数据的要素数、几何、字段类型、范围与版本。产物是 JSON
              摘要。
            </p>
          </>
        )}
        <label className="field-label spaced" htmlFor="prompt">
          任务描述
        </label>
        <textarea
          id="prompt"
          rows={3}
          value={workspace.prompt}
          placeholder="例如：查询医院设施；查看数据字段；生成缓冲区"
          onChange={(event) => workspace.setPrompt(event.target.value)}
        />
        <p className="muted">
          Jev 会把任务文字与选定数据的简短元信息发送至
          TypeSafe。用户输入的文字可能包含坐标。完整要素与属性不发送；建议会切换工具表单，参数仍由表单确定，运行需要显式点击。
        </p>
        <button
          className="wide-button secondary"
          onClick={() => void workspace.identify()}
          disabled={
            !workspace.jevConfigured ||
            workspace.decisionBusy ||
            workspace.dataBusy
          }
        >
          {workspace.decisionBusy
            ? "Jev 识别中…"
            : workspace.jevConfigured
              ? "Jev 识别工具"
              : "Jev 未配置"}
        </button>
        {workspace.decision && (
          <div className="decision-line">
            {workspace.decision.choice === "unsupported"
              ? "当前注册工具不支持该描述"
              : "匹配：" + workspace.decision.choice + " · 等待显式运行"}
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
              <p className="muted">置信度描述候选分布，不代表任务成功率。</p>
            </details>
          </div>
        )}
        {workspace.decisionError && (
          <p className="message error" role="alert">
            {workspace.decisionError}
          </p>
        )}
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
          disabled={
            workspace.busy ||
            workspace.dataBusy ||
            workspace.service !== "online"
          }
        >
          <Play size={15} />
          {workspace.busy
            ? "分析运行中…"
            : isBuffer
              ? (workspace.bufferMode === "point" ? "运行点缓冲区" : "运行数据缓冲区")
              : workspace.toolId === "vector.intersection" ? "执行面掩膜叠加" : isQuery
                ? "执行数据查询"
                : "生成数据摘要"}
        </button>
      </div>
    </div>
  );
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
        <div className="section-label">本次成果</div>
        <p className="muted">暂无成果。在分析面板选择工具与参数并显式运行。</p>
      </div>
    );
  const geographic = mapArtifact(artifact);
  return (
    <div className="panel-stack">
      <div className="section-label">
        本次成果 <span>成功</span>
      </div>
      <div className="result-entry">
        <strong>
          {artifact.type === "DatasetSummary"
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
          {artifact.type === "DatasetSummary" ? "JSON" : "完整 GeoJSON"}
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
          {artifact.type === "DatasetSummary" ? (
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
  const geographic = activeData && activeData.type !== "DatasetSummary";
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
              {activeData.type === "DatasetSummary" ? (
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
