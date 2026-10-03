import test from "node:test";
import assert from "node:assert/strict";
import { createSourcesController, sourceCreate, sourceImport, SOURCE_PRESETS, type SourcesApi, type SourceDraft } from "../src/lib/sources.ts";
import { SOURCE_ADAPTERS, defineSourceAdapters, sourceKindName } from "../src/lib/sourceAdapters.ts";
import type { DatasetDescriptor, SourceRecord, SourceKind } from "../src/types.ts";
function deferred<T>() {
  let resolve!: (value: T) => void, reject!: (cause: unknown) => void;
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail; });
  return { promise, resolve, reject };
}
const record = (id: string, kind: SourceKind = "ogc_features"): SourceRecord => ({
  id, name: id, kind, endpoint: SOURCE_PRESETS[kind].endpoint, created_at: "now",
  collections: [{ id: SOURCE_PRESETS[kind].collectionId, title: "Collection" }], collections_truncated: false,
});
const dataset: DatasetDescriptor = {
  id: "snapshot", name: "snapshot", version: 1, feature_count: 0, geometry_types: [],
  fields: [], bbox: null, byte_size: 1, created_at: "now",
};
function fixture(overrides: Partial<SourcesApi> = {}) {
  let view = 0;
  const catalog = [record("A"), record("B", "arcgis_features")];
  const imports: { id: string; body: unknown }[] = [], accepted: boolean[] = [], saved: string[] = [];
  const api: SourcesApi = {
    sources: async () => ({ sources: [...catalog] }),
    importSource: async (id, body) => { imports.push({ id, body }); return dataset; },
    ...overrides,
    createSource: async body => {
      const item = overrides.createSource ? await overrides.createSource(body) : { ...record("new", body.kind), ...body };
      catalog.push(item); return item;
    },
  };
  const captureView = () => { const token = ++view; return () => token === view; };
  const store = createSourcesController({
    captureView,
    onSnapshot: async (description, current) => { saved.push(description.id); const shown = current(); accepted.push(shown); return shown; },
  }, api);
  return { store, imports, accepted, saved, captureView, navigate: () => { view++; } };
}

test("presets only fill the draft; discovery and import require explicit action", async () => {
  let calls = 0;
  const f = fixture({ createSource: async () => { calls++; return record("new"); } });
  f.store.preset("ogc_features");
  assert.equal(calls, 0); assert.equal(f.store.getSnapshot().selectedId, "");
  assert.equal(f.store.getSnapshot().draft.collectionId, "");
  await f.store.importSnapshot();
  assert.equal(f.imports.length, 0);
  await f.store.discover();
  assert.equal(calls, 1); assert.equal(f.store.getSnapshot().selectedId, "new");
  assert.equal(f.store.getSnapshot().draft.collectionId, "obs");
  await f.store.importSnapshot();
  assert.deepEqual(f.imports[0], { id: "new", body: { collection_id: "obs", name: SOURCE_PRESETS.ogc_features.snapshotName, max_features: 1000 } });
});

test("connection edits clear mismatched discovery and imports bind by selected source ID", async () => {
  const f = fixture(); await f.store.refresh(); f.store.select("A");
  f.store.patch({ endpoint: "https://demo.pygeoapi.io/other" });
  assert.equal(f.store.getSnapshot().selectedId, ""); assert.equal(f.store.getSnapshot().draft.collectionId, "");
  await f.store.importSnapshot(); assert.equal(f.imports.length, 0);
  f.store.select("B"); f.store.patch({ collectionId: "obs" });
  await f.store.importSnapshot(); assert.equal(f.imports.length, 0);
  f.store.patch({ collectionId: "0" }); await f.store.importSnapshot();
  assert.equal(f.imports[0].id, "B");
  f.store.patch({ kind: "ogc_features" });
  assert.equal(f.store.getSnapshot().selectedId, "");
});

test("a late registration cannot replace source B but persists in the saved catalog", async () => {
  const request = deferred<SourceRecord>();
  const f = fixture({ createSource: async () => request.promise });
  await f.store.refresh(); f.store.preset("ogc_features");
  const pending = f.store.discover();
  f.store.select("B"); request.resolve(record("late-A")); await pending;
  assert.equal(f.store.getSnapshot().selectedId, "B");
  assert.equal(f.store.getSnapshot().draft.kind, "arcgis_features");
  assert.equal(f.store.getSnapshot().busy, null);
  assert.ok(f.store.getSnapshot().sources.some(item => item.id === "late-A"));
  assert.equal(f.store.getSnapshot().error, "");
});

test("a late registration after global navigation never selects the connection", async () => {
  const request = deferred<SourceRecord>(); const f = fixture({ createSource: async () => request.promise });
  f.store.preset("ogc_features"); const pending = f.store.discover(); f.navigate();
  request.resolve(record("late")); await pending;
  assert.equal(f.store.getSnapshot().selectedId, ""); assert.equal(f.store.getSnapshot().busy, null);
});

for (const action of ["source", "parameters", "navigation", "close", "reset"] as const) {
  test("late import after " + action + " remains saved without adopting the map", async () => {
    const request = deferred<DatasetDescriptor>();
    const f = fixture({ importSource: async () => request.promise });
    await f.store.refresh(); f.store.select("A");
    const pending = f.store.importSnapshot(); assert.equal(f.store.getSnapshot().busy, "import");
    if (action === "source") f.store.select("B");
    if (action === "parameters") f.store.patch({ bbox: "1,2,3,4" });
    if (action === "navigation") f.navigate();
    if (action === "close") f.store.invalidate();
    if (action === "reset") f.store.reset();
    request.resolve(dataset); await pending;
    assert.deepEqual(f.saved, ["snapshot"]); assert.deepEqual(f.accepted, [false]);
    assert.equal(f.store.getSnapshot().busy, null);
    if (action === "source") assert.equal(f.store.getSnapshot().selectedId, "B");
    if (action === "reset") assert.equal(f.store.getSnapshot().selectedId, "");
  });
}

test("old request completion cannot clear a newer operation's busy state or error", async () => {
  const old = deferred<DatasetDescriptor>(), next = deferred<DatasetDescriptor>(); let calls = 0;
  const f = fixture({ importSource: async () => ++calls === 1 ? old.promise : next.promise });
  await f.store.refresh(); f.store.select("A");
  const first = f.store.importSnapshot();
  assert.equal(await f.store.importSnapshot(), undefined); assert.equal(calls, 1);
  f.store.patch({ snapshotName: "new snapshot" }); const second = f.store.importSnapshot();
  old.reject(new Error("old error")); await first;
  assert.equal(f.store.getSnapshot().busy, "import"); assert.equal(f.store.getSnapshot().error, "");
  next.resolve(dataset); await second;
  assert.equal(f.store.getSnapshot().busy, null); assert.equal(f.store.getSnapshot().error, "");
  assert.deepEqual(f.accepted, [true]);
});

test("failed imports show a useful error without claiming a snapshot exists", async () => {
  const f = fixture({ importSource: async () => { throw new Error("413 完整查询超出资源上限"); } });
  await f.store.refresh(); f.store.select("A"); await f.store.importSnapshot();
  assert.match(f.store.getSnapshot().error, /413/); assert.equal(f.store.getSnapshot().message, "");
  assert.deepEqual(f.saved, []);
});

test("snapshot feature fetch also respects a later navigation", async () => {
  const features = deferred<boolean>(), f = fixture(); await f.store.refresh(); f.store.select("A");
  let shown = false, refreshed = false;
  f.store.updateOptions({
    captureView: f.captureView,
    onSnapshot: async (_, current) => { refreshed = true; await features.promise; shown = current(); return shown; },
  });
  const pending = f.store.importSnapshot(); await Promise.resolve();
  f.store.reset(); features.resolve(true); await pending;
  assert.equal(refreshed, true); assert.equal(shown, false);
});

test("saved source list survives reset, and stale catalog reads cannot replace a new refresh", async () => {
  const first = deferred<{ sources: SourceRecord[] }>(), second = deferred<{ sources: SourceRecord[] }>(); let calls = 0;
  const f = fixture({ sources: async () => ++calls === 1 ? first.promise : second.promise });
  const a = f.store.refresh(), b = f.store.refresh();
  second.resolve({ sources: [record("B")] }); await b; first.resolve({ sources: [record("A")] }); await a;
  f.store.select("B"); f.store.reset();
  assert.deepEqual(f.store.getSnapshot().sources.map(item => item.id), ["B"]);
  assert.equal(f.store.getSnapshot().catalogBusy, false);
});

test("source helpers reject invalid caps, bbox, collection, and root URLs", () => {
  const valid: SourceDraft = { ...SOURCE_PRESETS.ogc_features };
  for (const maxFeatures of ["", "0", "1.2", "10001", "1e3", "true", "NaN"])
    assert.throws(() => sourceImport({ ...valid, maxFeatures }, record("A")));
  for (const bbox of ["1,2,1,3", "-181,0,0,1", "0,-91,1,1", "0,0,181,1", "0,0,1,91", "0,,1,2", "NaN,0,1,2", "0,0,1"])
    assert.throws(() => sourceImport({ ...valid, bbox }, record("A")));
  assert.deepEqual(sourceImport({ ...valid, bbox: "-180,-90,180,90", maxFeatures: "10000" }, record("A")).bbox, [-180, -90, 180, 90]);
  for (const endpoint of ["http://example.com", "https://user:secret@example.com", "https://example.com?key=a", "https://example.com#root", "https://example.com:8443", "bad", "https://example.com/ bad"])
    assert.throws(() => sourceCreate({ ...valid, endpoint }));
});

test("successful adoption can advance the shared view gate and still reports real success", async () => {
  const f = fixture(); await f.store.refresh(); f.store.select("A");
  f.store.updateOptions({
    captureView: f.captureView,
    onSnapshot: async (_, current) => {
      assert.equal(current(), true); f.navigate(); return true;
    },
  });
  await f.store.importSnapshot();
  assert.match(f.store.getSnapshot().message, /已保存完整查询快照/);
  assert.equal(f.store.getSnapshot().busy, null);
});

test("saved snapshot and failed feature-view load have distinct feedback", async () => {
  const f = fixture(); await f.store.refresh(); f.store.select("A");
  f.store.updateOptions({
    captureView: f.captureView,
    onSnapshot: async () => { throw new Error("502 feature fetch"); },
  });
  await f.store.importSnapshot();
  assert.match(f.store.getSnapshot().error, /快照已保存到目录，但视图加载失败/);
  assert.equal(f.store.getSnapshot().message, "");
  assert.equal(f.store.getSnapshot().busy, null);
});

test("GeoJSON preset fills only parameters and saved sources bind data by ID", async () => {
  let discoveries = 0;
  const f = fixture({ createSource: async () => { discoveries++; return record("cities", "geojson"); } });
  f.store.preset("geojson");
  assert.equal(discoveries, 0);
  assert.equal(f.store.getSnapshot().draft.collectionId, "");
  assert.equal(f.store.getSnapshot().draft.bbox, "");
  assert.match(f.store.getSnapshot().draft.endpoint, /8629c620/);
  await f.store.discover();
  assert.equal(f.store.getSnapshot().draft.collectionId, "data");
  await f.store.importSnapshot();
  assert.deepEqual(f.imports[0], { id: "cities", body: { collection_id: "data", name: SOURCE_PRESETS.geojson.snapshotName, max_features: 1000 } });
});

test("late GeoJSON import after selecting another saved source cannot adopt the view", async () => {
  const pending = deferred<DatasetDescriptor>();
  const f = fixture({ sources: async () => ({ sources: [record("cities", "geojson"), record("A")] }), importSource: async () => pending.promise });
  await f.store.refresh(); f.store.select("cities");
  const operation = f.store.importSnapshot();
  f.store.select("A"); pending.resolve(dataset); await operation;
  assert.deepEqual(f.accepted, [false]);
  assert.equal(f.store.getSnapshot().selectedId, "A");
});

test("unknown backend kinds show their actual kind and cannot be used by the Web editor", async () => {
  const unknown = { ...record("future"), kind: "future_source" };
  const f = fixture({ sources: async () => ({ sources: [unknown] }) });
  await f.store.refresh(); f.store.select("future");
  assert.match(f.store.getSnapshot().error, /Web.*future_source/);
  assert.equal(f.store.getSnapshot().selectedId, "");
  await f.store.importSnapshot(); assert.equal(f.imports.length, 0);
  assert.equal(sourceKindName("geojson"), "GeoJSON FeatureCollection");
  assert.equal(sourceKindName("future_source"), "未知来源类型（future_source）");
  assert.throws(() => sourceImport(SOURCE_PRESETS.ogc_features, unknown), /future_source/);
});

test("source registry rejects duplicate IDs and inconsistent preset kinds", () => {
  const descriptor = SOURCE_ADAPTERS.get("geojson")!;
  assert.throws(() => defineSourceAdapters([descriptor, descriptor]), /重复.*geojson/);
  assert.throws(() => defineSourceAdapters([{ ...descriptor, preset: SOURCE_PRESETS.ogc_features }]), /不一致/);
});
