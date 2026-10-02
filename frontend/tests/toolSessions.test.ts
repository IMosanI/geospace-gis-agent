import test from "node:test";
import assert from "node:assert/strict";
import {
  createToolSessionsController, TOOL_IDS,
  type SessionResult, type ToolId, type ToolSessionsApi, type ToolSessionsOptions,
} from "../src/lib/toolSessions.ts";
import { DEFAULT_QUERY } from "../src/lib/workflow.ts";
import type { Artifact, DatasetDescriptor, Run } from "../src/types.ts";

const empty: Artifact = { type: "FeatureCollection", features: [] };
const polygon: Artifact = { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [] } };
const descriptor = (id: string, geometry_types = ["Point"], feature_count = 1): DatasetDescriptor => ({
  id, name: id, version: 1, feature_count, geometry_types,
  fields: [{ name: "", type: "mixed" }, { name: "count", type: "number" }],
  bbox: null, byte_size: 1, created_at: "",
});
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail; });
  return { promise, resolve, reject };
}
function succeeded(id: string, tool_id: ToolId): Run {
  return { id, tool_id, status: "succeeded", artifact_id: "artifact-" + id, error: null };
}
function fixture(overrides: Partial<ToolSessionsApi> = {}) {
  const submitted: { toolId: string; input: Record<string, unknown>; prompt: string }[] = [];
  const logs: string[] = [];
  const completions: { result: SessionResult; current: boolean }[] = [];
  const options: ToolSessionsOptions = {
    datasets: [descriptor("source"), descriptor("other"), descriptor("mask", ["Polygon"]), descriptor("empty-mask", [], 0)],
    service: "online", tools: TOOL_IDS.map(id => ({ id, name: id })),
    onLog: message => { logs.push(message); },
    onComplete: (result, current) => { completions.push({ result, current }); },
  };
  const api: ToolSessionsApi = {
    createRun: async (toolId, input, prompt) => {
      submitted.push({ toolId, input, prompt });
      return succeeded("r" + submitted.length, toolId as ToolId);
    },
    run: async id => succeeded(id, "vector.query"),
    artifact: async id => {
      const toolId = submitted[Number(id.replace("artifact-r", "")) - 1]?.toolId;
      return toolId === "data.describe" ? { type: "DatasetSummary" } : toolId === "vector.buffer" && submitted[Number(id.replace("artifact-r", "")) - 1]?.input.geometry ? polygon : empty;
    },
    ...overrides,
  };
  const store = createToolSessionsController(options, api, { wait: async () => {}, attempts: 2 });
  return { store, options, submitted, logs, completions };
}

test("each tool seeds once, owns its draft and only its point selection changes", () => {
  const { store } = fixture();
  store.ensure("vector.buffer", "source");
  store.ensure("vector.query", "other");
  store.ensure("vector.buffer", "other");
  store.pickPoint("vector.buffer", [114, 22]);
  assert.equal(store.getSnapshot()["vector.buffer"].draft.sourceId, "source");
  assert.deepEqual(store.getSnapshot()["vector.buffer"].draft.point, [114, 22]);
  assert.equal(store.getSnapshot()["vector.query"].draft.sourceId, "other");
  assert.equal(store.getSnapshot()["vector.query"].revision, 0);
  assert.notEqual(store.getSnapshot()["vector.buffer"].draft.query, store.getSnapshot()["vector.query"].draft.query);
});

test("real execution constructs all four tools, both buffer modes and explicit query values", async () => {
  const { store, submitted, completions } = fixture();
  store.pickPoint("vector.buffer", [180, -90]);
  store.patch("vector.buffer", { distance: "100000", unit: "m", prompt: "point task" });
  assert.equal((await store.execute("vector.buffer"))?.artifact.type, "Feature");
  assert.deepEqual(submitted[0], { toolId: "vector.buffer", input: { geometry: { type: "Point", coordinates: [180, -90] }, distance: 100000, unit: "m" }, prompt: "point task" });
  store.patch("vector.buffer", { sourceId: "source", bufferMode: "dataset", distance: "2", unit: "km", dissolve: false });
  assert.equal((await store.execute("vector.buffer"))?.artifact.type, "FeatureCollection");
  assert.deepEqual(submitted[1].input, { source: { kind: "dataset", id: "source" }, distance: 2, unit: "km", dissolve: false });
  store.ensure("vector.query", "other");
  store.patch("vector.query", { query: { ...DEFAULT_QUERY, bbox: "114,22,115,23", field: "", valueType: "boolean", value: "false" } });
  assert.equal((await store.execute("vector.query"))?.artifact.type, "FeatureCollection");
  assert.deepEqual(submitted[2].input, { dataset_id: "other", bbox: [114, 22, 115, 23], field: "", operator: "eq", value: false });
  store.patch("vector.query", { query: { ...DEFAULT_QUERY, field: "", valueType: "null" } });
  await store.execute("vector.query");
  assert.equal(submitted[3].input.value, null);
  store.ensure("vector.intersection", "source");
  store.patch("vector.intersection", { maskId: "empty-mask" });
  await store.execute("vector.intersection");
  assert.deepEqual(submitted[4].input, { left: { kind: "dataset", id: "source" }, right: { kind: "dataset", id: "empty-mask" } });
  store.ensure("data.describe", "other");
  assert.equal((await store.execute("data.describe"))?.artifact.type, "DatasetSummary");
  assert.deepEqual(submitted[5].input, { dataset_id: "other" });
  assert.ok(completions.every(completion => completion.current));
});

test("same accepted request is guarded synchronously while independent tools run together", async () => {
  const request = deferred<Run>();
  let calls = 0;
  const { store } = fixture({ createRun: async toolId => { calls++; return toolId === "vector.query" ? request.promise : succeeded("other", toolId as ToolId); }, artifact: async () => empty });
  store.ensure("vector.query", "source");
  store.ensure("vector.intersection", "other");
  store.patch("vector.intersection", { maskId: "mask" });
  const first = store.execute("vector.query");
  assert.equal(await store.execute("vector.query"), null);
  assert.equal(calls, 1);
  assert.ok(await store.execute("vector.intersection"));
  assert.equal(store.getSnapshot()["vector.query"].busy, true);
  request.resolve(succeeded("first", "vector.query"));
  assert.ok(await first);
  assert.equal(calls, 2);
});

test("editing during createRun keeps the true snapshot and records late success as history", async () => {
  const request = deferred<Run>();
  let acceptedInput: Record<string, unknown> | undefined;
  let acceptedPrompt = "";
  const { store, logs, completions } = fixture({ createRun: async (_id, input, prompt) => { acceptedInput = input; acceptedPrompt = prompt; return request.promise; }, artifact: async () => polygon });
  const point: [number, number] = [114, 22];
  store.patch("vector.buffer", { point, distance: "3", prompt: "original" });
  const pending = store.execute("vector.buffer");
  point[0] = 0;
  store.patch("vector.buffer", { distance: "5", point: [115, 23], prompt: "new" });
  const changed = store.getSnapshot()["vector.buffer"];
  request.resolve(succeeded("late", "vector.buffer"));
  const result = await pending;
  assert.ok(result);
  assert.deepEqual(acceptedInput, { geometry: { type: "Point", coordinates: [114, 22] }, distance: 3, unit: "km" });
  assert.equal(acceptedPrompt, "original");
  assert.equal(store.getSnapshot()["vector.buffer"], changed);
  assert.equal(store.isCurrent(result), false);
  assert.equal(completions[0].current, false);
  assert.match(logs.at(-1)!, /参数已改变，成果保存为历史/);
  assert.deepEqual(changed.submittedInput, acceptedInput);
});

test("editing retains an old result and a late old artifact cannot overwrite a newer run", async () => {
  const oldArtifact = deferred<Artifact>();
  let calls = 0;
  const { store, completions } = fixture({
    createRun: async () => succeeded("run-" + ++calls, "vector.query"),
    artifact: async id => id === "artifact-run-2" ? oldArtifact.promise : empty,
  });
  store.ensure("vector.query", "source");
  const first = await store.execute("vector.query");
  assert.ok(first);
  store.patch("vector.query", { sourceId: "other" });
  assert.equal(store.getSnapshot()["vector.query"].artifact, first.artifact);
  assert.equal(store.getSnapshot()["vector.query"].run?.id, first.run.id);
  assert.notEqual(store.getSnapshot()["vector.query"].resultRevision, store.getSnapshot()["vector.query"].revision);
  assert.equal(store.isCurrent(first), false);
  const pending = store.execute("vector.query");
  await Promise.resolve(); // createRun reaches artifact fetch.
  assert.equal(store.getSnapshot()["vector.query"].run?.id, first.run.id);
  store.patch("vector.query", { sourceId: "source" });
  const latest = await store.execute("vector.query");
  assert.ok(latest);
  oldArtifact.resolve({ type: "FeatureCollection", features: [], metadata: { matched_count: 0 } });
  const old = await pending;
  assert.ok(old);
  assert.equal(store.getSnapshot()["vector.query"].run?.id, latest.run.id);
  assert.equal(store.isCurrent(latest), true);
  assert.equal(store.isCurrent(old), false);
  assert.deepEqual(completions.map(item => item.current), [true, true, false]);
});

test("stale accepted jobs still poll to completion using their actual run id", async () => {
  const polling = deferred<Run>();
  const ids: string[] = [];
  const { store, completions } = fixture({
    createRun: async () => ({ ...succeeded("server-run", "vector.query"), status: "running", artifact_id: null }),
    run: async id => { ids.push(id); return polling.promise; }, artifact: async () => empty,
  });
  store.ensure("vector.query", "source");
  const pending = store.execute("vector.query");
  await Promise.resolve(); await Promise.resolve();
  store.patch("vector.query", { sourceId: "other" });
  polling.resolve(succeeded("server-run", "vector.query"));
  assert.ok(await pending);
  assert.deepEqual(ids, ["server-run"]);
  assert.equal(completions[0].current, false);
});

test("reset isolates generations even when a new run reuses the same revision", async () => {
  const oldRequest = deferred<Run>();
  let calls = 0;
  const { store, logs, completions } = fixture({ createRun: async () => ++calls === 1 ? oldRequest.promise : succeeded("new", "vector.query"), artifact: async () => empty });
  store.ensure("vector.query", "source");
  const pending = store.execute("vector.query");
  store.reset();
  assert.equal(store.getSnapshot()["vector.query"].initialized, false);
  assert.equal(store.getSnapshot()["vector.query"].submittedInput, null);
  store.ensure("vector.query", "other");
  const latest = await store.execute("vector.query");
  const logCount = logs.length;
  oldRequest.resolve(succeeded("old", "vector.query"));
  assert.equal(await pending, null);
  assert.equal(logs.length, logCount);
  assert.deepEqual(completions.map(item => item.result.run.id), ["new"]);
  assert.equal(store.getSnapshot()["vector.query"].run?.id, "new");
  assert.ok(latest && store.isCurrent(latest));
});

test("dispose suppresses all late effects and strict effect reactivation permits a fresh request", async () => {
  const oldRequest = deferred<Run>();
  let calls = 0;
  const { store, logs, completions } = fixture({ createRun: async () => ++calls === 1 ? oldRequest.promise : succeeded("active", "vector.query"), artifact: async () => empty });
  store.ensure("vector.query", "source");
  const pending = store.execute("vector.query");
  store.dispose();
  const logCount = logs.length;
  oldRequest.resolve(succeeded("abandoned", "vector.query"));
  assert.equal(await pending, null);
  assert.equal(logs.length, logCount);
  assert.equal(completions.length, 0);
  assert.equal(await store.execute("vector.query"), null);
  store.activate();
  assert.equal(store.getSnapshot()["vector.query"].busy, false);
  assert.ok(await store.execute("vector.query"));
});

test("validation checks current service registry, catalog IDs, masks, points and query helpers before submitting", async () => {
  const { store, options, submitted } = fixture();
  store.ensure("vector.query", "source");
  store.updateOptions({ ...options, service: "offline" });
  assert.equal(await store.execute("vector.query"), null);
  assert.match(store.getSnapshot()["vector.query"].error, /服务未连接/);
  store.updateOptions({ ...options, tools: [] });
  await store.execute("vector.query");
  assert.match(store.getSnapshot()["vector.query"].error, /未注册/);
  store.updateOptions(options);
  for (const query of [
    { ...DEFAULT_QUERY, bbox: "114,22,114,23" },
    { ...DEFAULT_QUERY, field: "count", valueType: "number" as const, value: "9007199254740993" },
    { ...DEFAULT_QUERY, field: "missing" },
    { ...DEFAULT_QUERY, field: "count", operator: "gte" as const, value: "3" },
  ]) {
    store.patch("vector.query", { query });
    assert.equal(await store.execute("vector.query"), null);
    assert.ok(store.getSnapshot()["vector.query"].error);
  }
  store.patch("vector.query", { sourceId: "removed" });
  await store.execute("vector.query");
  assert.match(store.getSnapshot()["vector.query"].error, /来源数据/);
  store.ensure("vector.intersection", "source");
  for (const maskId of ["source", "removed", ""]) {
    store.patch("vector.intersection", { maskId });
    assert.equal(await store.execute("vector.intersection"), null);
  }
  for (const point of [[181, 22], [114, 91], [NaN, 22], [114, Infinity]] as [number, number][]) {
    store.pickPoint("vector.buffer", point);
    assert.equal(await store.execute("vector.buffer"), null);
    assert.match(store.getSnapshot()["vector.buffer"].error, /经纬度/);
  }
  store.patch("vector.buffer", { point: [114, 22], distance: "100.001" });
  await store.execute("vector.buffer");
  assert.match(store.getSnapshot()["vector.buffer"].error, /100 km/);
  assert.equal(submitted.length, 0);
});

test("HTTP and artifact errors clear busy without affecting another session or accepting wrong output", async () => {
  const { store, completions } = fixture({ createRun: async () => { throw new Error("422 invalid topology"); } });
  store.ensure("vector.query", "source");
  const other = store.getSnapshot()["vector.buffer"];
  assert.equal(await store.execute("vector.query"), null);
  assert.equal(store.getSnapshot()["vector.query"].busy, false);
  assert.match(store.getSnapshot()["vector.query"].error, /422/);
  assert.equal(store.getSnapshot()["vector.buffer"], other);
  assert.equal(completions.length, 0);
  const wrong = fixture({ artifact: async () => ({ type: "DatasetSummary" }) });
  wrong.store.ensure("vector.query", "source");
  await wrong.store.execute("vector.query");
  assert.match(wrong.store.getSnapshot()["vector.query"].error, /成果类型/);
  assert.equal(wrong.store.getSnapshot()["vector.query"].artifact, null);
  assert.equal(wrong.completions.length, 0);
});

test("a late error cannot replace a changed session or clear its newer busy request", async () => {
  const firstRequest = deferred<Run>();
  const secondRequest = deferred<Run>();
  let calls = 0;
  const { store } = fixture({ createRun: async () => ++calls === 1 ? firstRequest.promise : secondRequest.promise, artifact: async () => empty });
  store.ensure("vector.query", "source");
  const old = store.execute("vector.query");
  store.patch("vector.query", { sourceId: "other" });
  const latest = store.execute("vector.query");
  firstRequest.reject(new Error("late 422"));
  assert.equal(await old, null);
  assert.equal(store.getSnapshot()["vector.query"].busy, true);
  assert.equal(store.getSnapshot()["vector.query"].error, "");
  secondRequest.resolve(succeeded("latest", "vector.query"));
  assert.ok(await latest);
});
