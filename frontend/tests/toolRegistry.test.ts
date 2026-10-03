import test from "node:test";
import assert from "node:assert/strict";
import { createToolRegistry, toolRegistry, bindToolForms } from "../src/modules/registry.ts";
import { createToolSessionsController } from "../src/lib/toolSessions.ts";
import type { ToolDefinition } from "../src/modules/types.ts";
import type { Run } from "../src/types.ts";
const custom: ToolDefinition = {
  id: "custom.fifth", title: "Fifth", category: "Extension",
  defaultDraft: () => ({...toolRegistry.require("data.describe").defaultDraft(), custom: {count: 7}}),
  buildInput: draft => ({custom: draft.custom}),
  acceptArtifact: artifact => artifact.type === "DatasetSummary",
};
test("registry rejects duplicate, empty and utility window IDs, and unknown tools have no query fallback", () => {
  for (const id of ["", "sources", "workflow", "toolbox"]) assert.throws(() => createToolRegistry([{...custom, id}]));
  assert.throws(() => createToolRegistry([custom, custom]));
  assert.equal(toolRegistry.get("unknown"), undefined);
  assert.throws(() => toolRegistry.require("unknown"));
});
test("fifth injected definition owns defaults, nested draft snapshots, input/result contract and stale response fence", async () => {
  const registry = createToolRegistry([...toolRegistry.definitions, custom]);
  let release!: (run: Run) => void;
  let input: Record<string, unknown> = {};
  const completed: boolean[] = [];
  const store = createToolSessionsController({datasets: [], service: "online", tools: [{id: custom.id, name: custom.title}], onLog: () => {}, onComplete: (_result, current) => completed.push(current)}, {
    createRun: async (_id, value) => {input = value; return new Promise(resolve => {release = resolve;});},
    run: async () => {throw new Error("unexpected polling");}, artifact: async () => ({type: "DatasetSummary"}),
  }, {registry});
  assert.deepEqual(store.getSnapshot()[custom.id].draft.custom, {count: 7});
  const pending = store.execute(custom.id);
  store.patch(custom.id, {custom: {count: 9}});
  assert.deepEqual(input, {custom: {count: 7}});
  assert.equal(store.getSnapshot()["vector.query"].revision, 0);
  release({id: "fifth-run", tool_id: custom.id, status: "succeeded", artifact_id: "a", error: null});
  assert.equal((await pending)?.artifact.type, "DatasetSummary");
  assert.deepEqual(completed, [false]);
  assert.equal(store.getSnapshot()[custom.id].artifact, null);
  store.reset();
  assert.deepEqual(store.getSnapshot()[custom.id].draft.custom, {count: 7});
});
test("injected artifact contract rejects incompatible output", async () => {
  const registry = createToolRegistry([custom]);
  const store = createToolSessionsController({datasets: [], service: "online", tools: [{id: custom.id, name: "Fifth"}], onLog: () => {}}, {
    createRun: async () => ({id: "r", tool_id: custom.id, status: "succeeded", artifact_id: "a", error: null}),
    run: async () => {throw new Error("unexpected polling");}, artifact: async () => ({type: "FeatureCollection", features: []}),
  }, {registry});
  assert.equal(await store.execute(custom.id), null);
  assert.match(store.getSnapshot()[custom.id].error, /成果类型/);
});


test("invalid IDs and incomplete contracts fail at composition, and form bindings are one-to-one", () => {
  for (const id of [" custom.fifth", "custom fifth", "__proto__", "constructor", "unsupported"])
    assert.throws(() => createToolRegistry([{...custom, id}]));
  assert.throws(() => createToolRegistry([{...custom, buildInput: null as unknown as ToolDefinition["buildInput"]}]));
  assert.throws(() => createToolRegistry([{...custom, defaultDraft: () => null as unknown as ReturnType<ToolDefinition["defaultDraft"]>}]));
  const registry = createToolRegistry([custom]);
  const Parameters = () => null;
  assert.throws(() => bindToolForms(registry, []));
  assert.throws(() => bindToolForms(registry, [{id: "unknown", Parameters}]));
  assert.throws(() => bindToolForms(registry, [{id: custom.id, Parameters}, {id: custom.id, Parameters}]));
  const bound = bindToolForms(registry, [{id: custom.id, Parameters}]);
  assert.equal(bound[0].id, custom.id);
  assert.equal(bound[0].Parameters, Parameters);
});

test("registry snapshots declarations and controller copies reused module defaults", async () => {
  const mutable = {...custom};
  const shared = custom.defaultDraft();
  mutable.defaultDraft = () => shared;
  const registry = createToolRegistry([mutable]);
  mutable.title = "changed by caller";
  assert.equal(registry.require(custom.id).title, "Fifth");
  const options = {datasets: [], service: "online" as const, tools: [], onLog: () => {}};
  const api = {createRun: async () => {throw new Error("must not submit");}, run: async () => {throw new Error("must not poll");}, artifact: async () => {throw new Error("must not fetch");}};
  const store = createToolSessionsController(options, api, {registry});
  (shared.custom as {count: number}).count = 99;
  assert.deepEqual(store.getSnapshot()[custom.id].draft.custom, {count: 7});
  assert.equal(store.isCurrent({toolId:"unknown", run: {id:"r",tool_id:"unknown",status:"succeeded",artifact_id:"a",error:null}, artifact:{type:"DatasetSummary"},revision:0}), false);
  await assert.rejects(store.execute("unknown"), /Unknown Web tool/);
});
