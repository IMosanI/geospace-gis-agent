import { toolRegistry, TOOL_IDS, type ToolRegistry } from "../modules/registry.ts";
import type { ToolId, ToolDraft } from "../modules/types.ts";
export { TOOL_IDS };
export type { ToolId, ToolDraft };
import type { Artifact, DatasetDescriptor, LogEntry, Position, Run, Tool } from "../types.ts";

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

function initialSessions(registry: ToolRegistry): Record<ToolId, ToolSession> {
  return Object.fromEntries(registry.definitions.map(definition => [definition.id, {
    toolId: definition.id,
    draft: copyDraft(definition.defaultDraft()),
    revision: 0, busy: false, error: "", run: null, artifact: null,
    submittedInput: null, resultRevision: null, initialized: false,
  }])) as Record<ToolId, ToolSession>;
}

// Copy nested editable values so neither a caller nor a later edit changes an accepted request.
function copyDraft(draft: ToolDraft): ToolDraft {
  return structuredClone(draft);
}

/** Central store, independent of visibility. Accepted stale runs still finish for execution history. */
export function createToolSessionsController(
  initialOptions: ToolSessionsOptions,
  api: ToolSessionsApi,
  polling: { wait?: () => Promise<void>; attempts?: number; registry?: ToolRegistry } = {},
) {
  const registry = polling.registry ?? toolRegistry;
  let options = initialOptions;
  let sessions = initialSessions(registry);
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
    registry.require(toolId);
    if (!active || sessions[toolId].initialized) return;
    replace(toolId, { initialized: true, draft: { ...sessions[toolId].draft, sourceId } });
  };
  const patch = (toolId: ToolId, changes: Partial<ToolDraft>) => {
    registry.require(toolId);
    if (!active) return;
    const session = sessions[toolId];
    requests.delete(toolId);
    replace(toolId, { draft: copyDraft({ ...session.draft, ...changes }), revision: session.revision + 1, busy: false, error: "", initialized: true });
  };
  const isCurrent = (result: SessionResult) => {
    const session = sessions[result.toolId];
    return active && !!session && session.revision === result.revision && session.resultRevision === result.revision && session.run?.id === result.run.id;
  };
  const execute = async (toolId: ToolId): Promise<SessionResult | null> => {
    if (!active || requests.has(toolId)) return null;
    ensure(toolId);
    const session = sessions[toolId];
    const draft = copyDraft(session.draft);
    let input: Record<string, unknown>;
    try {
      if (options.service !== "online") throw new Error("服务未连接，请重试连接。");
      if (!options.tools.some(tool => tool.id === toolId)) throw new Error("服务未注册当前工具。");
      input = registry.require(toolId).buildInput(draft, options.datasets);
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
      if (!registry.require(toolId).acceptArtifact(artifact, draft)) throw new Error("服务返回的成果类型与工具不一致。");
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
    reset: () => { epoch++; requests.clear(); sessions = initialSessions(registry); notify(); },
    // React strict effects may reactivate this store; the incremented epoch rejects old requests.
    activate: () => { active = true; notify(); },
    dispose: () => {
      active = false; epoch++; requests.clear();
      // A strict-effect remount can reuse the draft, but cannot inherit an abandoned busy flag.
      sessions = Object.fromEntries(registry.definitions.map(definition => [definition.id, { ...sessions[definition.id], busy: false }])) as Record<ToolId, ToolSession>;
    },
  };
}
