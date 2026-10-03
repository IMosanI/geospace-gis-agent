import type { DatasetDescriptor, SourceCreate, SourceImport, SourceKind, SourceRecord } from "../types.ts";

export type SourceDraft = {
  kind: SourceKind; name: string; endpoint: string;
  collectionId: string; snapshotName: string; bbox: string; maxFeatures: string;
};
export type SourceState = {
  sources: SourceRecord[]; selectedId: string; draft: SourceDraft;
  busy: "discover" | "import" | null; catalogBusy: boolean;
  error: string; catalogError: string; message: string;
};
export type SourcesApi = {
  sources: () => Promise<{ sources: SourceRecord[] }>;
  createSource: (source: SourceCreate) => Promise<SourceRecord>;
  importSource: (id: string, request: SourceImport) => Promise<DatasetDescriptor>;
};
export type SourcesOptions = {
  captureView: () => () => boolean;
  onSnapshot: (dataset: DatasetDescriptor, isCurrent: () => boolean) => Promise<boolean>;
};
export const SOURCE_PRESETS = {
  ogc_features: {
    kind: "ogc_features", name: "公开观察点 / pygeoapi",
    endpoint: "https://demo.pygeoapi.io/stable", collectionId: "obs",
    snapshotName: "公开观察点快照（示例）", bbox: "", maxFeatures: "1000",
  },
  arcgis_features: {
    kind: "arcgis_features", name: "公开地震 / ArcGIS",
    endpoint: "https://sampleserver6.arcgisonline.com/arcgis/rest/services/Earthquakes_Since1970/FeatureServer",
    collectionId: "0", snapshotName: "加州地震快照（示例）",
    bbox: "-125,32,-114,42", maxFeatures: "1000",
  },
} satisfies Record<SourceKind, SourceDraft>;
const initialDraft = (): SourceDraft => ({ kind: "ogc_features", name: "", endpoint: "", collectionId: "", snapshotName: "", bbox: "", maxFeatures: "1000" });
const errorText = (cause: unknown) => cause instanceof Error ? cause.message : "在线服务请求失败，请重试。";

export function sourceCreate(draft: SourceDraft): SourceCreate {
  const name = draft.name.trim(), endpoint = draft.endpoint.trim();
  if (!name || name.length > 200) throw new Error("连接名须为 1–200 字符。");
  if (!endpoint || endpoint.length > 2048) throw new Error("请填写服务根 URL（最多 2048 字符）。");
  let url: URL;
  try { url = new URL(endpoint); } catch { throw new Error("服务根 URL 无效，请输入 HTTPS 地址。"); }
  if (url.protocol !== "https:" || (url.port && url.port !== "443") || url.username || url.password || url.search || url.hash || /[\u0000- \u007f]/.test(endpoint))
    throw new Error("服务根 URL 须为 HTTPS / 443，且不含凭据、查询参数、片段或空白控制字符。");
  return { name, kind: draft.kind, endpoint };
}

export function sourceImport(draft: SourceDraft, source: SourceRecord | undefined): SourceImport {
  if (!source || source.kind !== draft.kind || source.endpoint !== draft.endpoint)
    throw new Error("请先发现并选择与当前服务一致的保存连接。");
  if (!source.collections.some(item => item.id === draft.collectionId))
    throw new Error("请选择当前连接的集合 / 图层。");
  const name = draft.snapshotName.trim();
  if (!name || name.length > 200) throw new Error("快照名称须为 1–200 字符。");
  const max_features = Number(draft.maxFeatures);
  if (!/^[0-9]+$/.test(draft.maxFeatures.trim()) || !Number.isInteger(max_features) || max_features < 1 || max_features > 10000)
    throw new Error("完整查询的资源上限须为 1–10000 的整数。");
  const request: SourceImport = { collection_id: draft.collectionId, name, max_features };
  if (draft.bbox.trim()) {
    const parts = draft.bbox.split(/[,，]/).map(item => item.trim());
    const values = parts.map(Number);
    if (parts.length !== 4 || parts.some(item => !item) || values.some(value => !Number.isFinite(value)))
      throw new Error("bbox 须填写四个有限经纬度：西,南,东,北。");
    const [west, south, east, north] = values;
    if (west < -180 || east > 180 || south < -90 || north > 90 || west >= east || south >= north)
      throw new Error("bbox 须在 WGS84 范围内，且西小于东、南小于北。");
    request.bbox = values as [number, number, number, number];
  }
  return request;
}

/** Kept outside the floating view so close/minimize never pretends to cancel a server request. */
export function createSourcesController(initialOptions: SourcesOptions, api: SourcesApi) {
  let options = initialOptions, active = true, revision = 0, catalogRevision = 0;
  let state: SourceState = { sources: [], selectedId: "", draft: initialDraft(), busy: null, catalogBusy: false, error: "", catalogError: "", message: "" };
  const listeners = new Set<() => void>();
  const set = (patch: Partial<SourceState>) => { if (!active) return; state = { ...state, ...patch }; listeners.forEach(listener => listener()); };
  const invalidate = () => { revision++; set({ busy: null, error: "", message: "" }); };
  const selected = () => state.sources.find(item => item.id === state.selectedId);
  const refresh = async () => {
    const token = ++catalogRevision;
    set({ catalogBusy: true, catalogError: "" });
    try {
      const { sources } = await api.sources();
      if (active && token === catalogRevision) set({ sources });
    } catch (cause) {
      if (active && token === catalogRevision) set({ catalogError: errorText(cause) });
    } finally {
      if (active && token === catalogRevision) set({ catalogBusy: false });
    }
  };
  const upsert = (source: SourceRecord) => set({ sources: [source, ...state.sources.filter(item => item.id !== source.id)] });
  const patch = (change: Partial<SourceDraft>) => {
    const mismatch = (change.kind !== undefined && change.kind !== state.draft.kind) || (change.endpoint !== undefined && change.endpoint !== state.draft.endpoint);
    invalidate();
    set({ draft: { ...state.draft, ...change, ...(mismatch ? { collectionId: "" } : {}) }, ...(mismatch ? { selectedId: "" } : {}) });
  };
  const select = (id: string) => {
    invalidate();
    const source = state.sources.find(item => item.id === id);
    if (!source) { set({ selectedId: "", draft: { ...state.draft, collectionId: "" } }); return; }
    const sample = SOURCE_PRESETS[source.kind];
    const isSample = source.endpoint.replace(/\/$/, "") === sample.endpoint;
    const collectionId = source.collections.some(item => item.id === (isSample ? sample.collectionId : state.draft.collectionId))
      ? (isSample ? sample.collectionId : state.draft.collectionId) : source.collections[0]?.id || "";
    set({ selectedId: id, draft: {
      ...state.draft, kind: source.kind, name: source.name, endpoint: source.endpoint, collectionId,
      snapshotName: isSample ? sample.snapshotName : source.name + " / 快照",
      bbox: isSample ? sample.bbox : "",
    } });
  };
  const preset = (kind: SourceKind) => { invalidate(); set({ selectedId: "", draft: { ...SOURCE_PRESETS[kind], collectionId: "" } }); };
  const discover = async () => {
    if (state.busy) return;
    let request: SourceCreate;
    try { request = sourceCreate(state.draft); } catch (cause) { set({ error: errorText(cause) }); return; }
    const token = ++revision, currentView = options.captureView();
    const current = () => active && token === revision && currentView();
    set({ busy: "discover", error: "", message: "" });
    try {
      const source = await api.createSource(request);
      upsert(source); void refresh();
      if (!current()) return;
      // Source IDs, rather than URL or collection labels, bind every import.
      select(source.id);
      set({ message: "发现成功；连接已保存，可重新加载后选择。", busy: null });
    } catch (cause) {
      if (current()) set({ error: errorText(cause) });
    } finally {
      if (active && token === revision) set({ busy: null });
    }
  };
  const importSnapshot = async () => {
    if (state.busy) return;
    const source = selected();
    let request: SourceImport;
    try { request = sourceImport(state.draft, source); } catch (cause) { set({ error: errorText(cause) }); return; }
    const sourceId = source!.id, token = ++revision, currentView = options.captureView();
    const current = () => active && token === revision && state.selectedId === sourceId && currentView();
    set({ busy: "import", error: "", message: "" });
    try {
      const dataset = await api.importSource(sourceId, request);
      // Refresh is unconditional: accepted old requests still create durable snapshots.
      let shown: boolean;
      try { shown = await options.onSnapshot(dataset, current); }
      catch (cause) {
        if (current()) set({ error: "快照已保存到目录，但视图加载失败：" + errorText(cause) });
        return;
      }
      // Successful adoption advances the shared view gate itself.
      if (active && token === revision && (shown || current())) set({ message: shown
        ? "已保存完整查询快照，并显示地图与源数据属性。"
        : "快照已保存到数据目录；请在目录中选择查看。" });
    } catch (cause) {
      if (current()) set({ error: errorText(cause) });
    } finally {
      if (active && token === revision) set({ busy: null });
    }
  };
  return {
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    getSnapshot: () => state, updateOptions: (next: SourcesOptions) => { options = next; },
    activate: () => { active = true; },
    dispose: () => { active = false; revision++; catalogRevision++; },
    patch, select, preset, refresh, discover, importSnapshot, invalidate,
    reset: () => { invalidate(); set({ selectedId: "", draft: initialDraft() }); },
  };
}
