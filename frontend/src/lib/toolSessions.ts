import {
  DEFAULT_QUERY,
  bufferDistance,
  expectedArtifact,
  polygonMask,
  queryInput,
  type QueryForm,
} from "./workflow.ts";
import type { Artifact, DatasetDescriptor, LogEntry, Position, Run, Tool } from "../types.ts";

export const TOOL_IDS = ["vector.buffer", "vector.query", "vector.intersection", "data.describe"] as const;
export type ToolId = (typeof TOOL_IDS)[number];
export type ToolDraft = {
  sourceId: string;
  maskId: string;
  point: Position | null;
  distance: string;
  unit: "km" | "m";
  bufferMode: "point" | "dataset";
  dissolve: boolean;
  query: QueryForm;
  prompt: string;
};
export type ToolSession = {
  toolId: ToolId;
  draft: ToolDraft;
  revision: number;
  busy: boolean;
  error: string;
  run: Run | null;
  artifact: Artifact | null;
  submittedInput: Record<string, unknown> | null;
  resultRevision: number | null;
  initialized: boolean;
};
export type SessionResult = { toolId: ToolId; run: Run; artifact: Artifact; revision: number };
export type ToolSessionsOptions = {
  datasets: DatasetDescriptor[];
  service: "checking" | "online" | "offline";
  tools: Tool[];
  onLog: (message: string, tone?: LogEntry["tone"]) => void;
  onComplete?: (result: SessionResult, current: boolean) => void;
};
export type ToolSessionsApi = {
  createRun: (toolId: string, input: Record<string, unknown>, prompt: string) => Promise<Run>;
  run: (id: string) => Promise<Run>;
  artifact: (id: string) => Promise<Artifact>;
};

function initialSessions(): Record<ToolId, ToolSession> {
  return Object.fromEntries(TOOL_IDS.map(toolId => [toolId, {
    toolId,
    draft: { sourceId: "", maskId: "", point: null, distance: "1", unit: "km", bufferMode: "point", dissolve: true, query: { ...DEFAULT_QUERY }, prompt: "" },
    revision: 0, busy: false, error: "", run: null, artifact: null,
    submittedInput: null, resultRevision: null, initialized: false,
  }])) as Record<ToolId, ToolSession>;
}

// Copy nested editable values so neither a caller nor a later edit changes an accepted request.
function copyDraft(draft: ToolDraft): ToolDraft {
  return { ...draft, point: draft.point ? [...draft.point] : null, query: { ...draft.query } };
}

function buildInput(toolId: ToolId, draft: ToolDraft, options: ToolSessionsOptions): Record<string, unknown> {
  if (options.service !== "online") throw new Error("服务未连接，请重试连接。");
  if (!options.tools.some(tool => tool.id === toolId)) throw new Error("服务未注册当前工具。");
  if (toolId === "vector.buffer" && draft.bufferMode === "point") {
    const distance = bufferDistance(draft.distance, draft.unit);
    if (!draft.point) throw new Error("请先在地图上选择中心点。");
    const [longitude, latitude] = draft.point;
    if (!Number.isFinite(longitude) || !Number.isFinite(latitude) || longitude < -180 || longitude > 180 || latitude < -90 || latitude > 90)
      throw new Error("中心点须为有效经纬度，经度范围 ±180°，纬度范围 ±90°。");
    return { geometry: { type: "Point", coordinates: [...draft.point] }, distance, unit: draft.unit };
  }
  const source = options.datasets.find(dataset => dataset.id === draft.sourceId);
  if (!source) throw new Error("请选择目录中的来源数据；所选数据可能已移除，请刷新并重选。");
  if (toolId === "vector.buffer")
    return { source: { kind: "dataset", id: source.id }, distance: bufferDistance(draft.distance, draft.unit), unit: draft.unit, dissolve: draft.dissolve };
  if (toolId === "vector.intersection") {
    const mask = options.datasets.find(dataset => dataset.id === draft.maskId);
    if (!polygonMask(mask)) throw new Error("请选择 Polygon / MultiPolygon 面掩膜（可为空集）。");
    return { left: { kind: "dataset", id: source.id }, right: { kind: "dataset", id: draft.maskId } };
  }
  if (toolId === "data.describe") return { dataset_id: source.id };
  if (draft.query.field !== null && !source.fields.some(field => field.name === draft.query.field))
    throw new Error("查询字段已不在来源数据中，请重选字段。");
  return queryInput(source.id, draft.query);
}

/** Central store, independent of visibility. Accepted stale runs still finish for execution history. */
export function createToolSessionsController(
  initialOptions: ToolSessionsOptions,
  api: ToolSessionsApi,
  polling: { wait?: () => Promise<void>; attempts?: number } = {},
) {
  let options = initialOptions;
  let sessions = initialSessions();
  let epoch = 0;
  let active = true;
  let requestId = 0;
  const requests = new Map<ToolId, number>();
  const listeners = new Set<() => void>();
  const wait = polling.wait ?? (() => new Promise<void>(resolve => globalThis.setTimeout(resolve, 800)));
  const notify = () => { for (const listener of listeners) listener(); };
  const replace = (toolId: ToolId, patch: Partial<ToolSession>) => {
    sessions = { ...sessions, [toolId]: { ...sessions[toolId], ...patch } };
    notify();
  };
  const ensure = (toolId: ToolId, sourceId = "") => {
    if (!active || sessions[toolId].initialized) return;
    replace(toolId, { initialized: true, draft: { ...sessions[toolId].draft, sourceId } });
  };
  const patch = (toolId: ToolId, changes: Partial<ToolDraft>) => {
    if (!active) return;
    const session = sessions[toolId];
    requests.delete(toolId);
    replace(toolId, { draft: copyDraft({ ...session.draft, ...changes }), revision: session.revision + 1, busy: false, error: "", initialized: true });
  };
  const isCurrent = (result: SessionResult) => {
    const session = sessions[result.toolId];
    return active && session.revision === result.revision && session.resultRevision === result.revision && session.run?.id === result.run.id;
  };
  const execute = async (toolId: ToolId): Promise<SessionResult | null> => {
    if (!active || requests.has(toolId)) return null;
    ensure(toolId);
    const session = sessions[toolId];
    const draft = copyDraft(session.draft);
    let input: Record<string, unknown>;
    try {
      input = buildInput(toolId, draft, options);
    } catch (cause) {
      replace(toolId, { error: cause instanceof Error ? cause.message : "参数错误" });
      return null;
    }
    const revision = session.revision;
    const requestEpoch = epoch;
    const identity = ++requestId;
    requests.set(toolId, identity); // Synchronous guard, before createRun or any React render.
    const alive = () => active && epoch === requestEpoch;
    const current = () => alive() && requests.get(toolId) === identity && sessions[toolId].revision === revision;
    replace(toolId, { busy: true, error: "", submittedInput: structuredClone(input) });
    if (!alive()) return null;
    options.onLog("已提交任务：" + toolId);
    if (!alive()) return null;
    try {
      let completed = await api.createRun(toolId, structuredClone(input), draft.prompt);
      if (!alive()) return null;
      for (let attempt = 0; !["succeeded", "failed"].includes(completed.status) && attempt < (polling.attempts ?? 30); attempt++) {
        await wait();
        if (!alive()) return null;
        completed = await api.run(completed.id);
        if (!alive()) return null;
      }
      if (completed.tool_id !== toolId) throw new Error("服务返回的运行工具与提交工具不一致。");
      if (completed.status !== "succeeded" || !completed.artifact_id)
        throw new Error(completed.error || "任务尚未完成。");
      const artifact = await api.artifact(completed.artifact_id);
      if (!alive()) return null;
      if (!expectedArtifact(toolId, artifact, draft.bufferMode)) throw new Error("服务返回的成果类型与工具不一致。");
      const result: SessionResult = { toolId, run: completed, artifact, revision };
      const accepted = current();
      if (accepted) replace(toolId, { run: completed, artifact, resultRevision: revision, busy: false });
      if (!alive()) return null;
      options.onLog("分析成功 · " + completed.id + (artifact.type === "FeatureCollection" ? " · 命中 " + artifact.features.length + " 条" : "") + (accepted ? "" : "（参数已改变，成果保存为历史）"), "success");
      if (!alive()) return null;
      options.onComplete?.(result, isCurrent(result));
      return alive() ? result : null;
    } catch (cause) {
      if (!alive()) return null;
      const message = cause instanceof Error ? cause.message : "分析失败";
      if (current()) replace(toolId, { error: message });
      if (alive()) options.onLog("分析失败：" + toolId + " · " + message, "error");
      return null;
    } finally {
      if (current()) {
        requests.delete(toolId);
        replace(toolId, { busy: false });
      }
    }
  };
  return {
    getSnapshot: () => sessions,
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    updateOptions: (next: ToolSessionsOptions) => { options = next; },
    ensure, patch,
    pickPoint: (toolId: ToolId, point: Position) => patch(toolId, { point }),
    execute, isCurrent,
    reset: () => { epoch++; requests.clear(); sessions = initialSessions(); notify(); },
    // React strict effects may reactivate this store; the incremented epoch rejects old requests.
    activate: () => { active = true; notify(); },
    dispose: () => {
      active = false; epoch++; requests.clear();
      // A strict-effect remount can reuse the draft, but cannot inherit an abandoned busy flag.
      sessions = Object.fromEntries(TOOL_IDS.map(toolId => [toolId, { ...sessions[toolId], busy: false }])) as Record<ToolId, ToolSession>;
    },
  };
}
