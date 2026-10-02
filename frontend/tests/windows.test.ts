import test from "node:test";
import assert from "node:assert/strict";
import { clampWindowRect, createWindowManager, toolWindowsReducer } from "../src/lib/windowLayout.ts";
import type { WindowAction, WindowManagerState } from "../src/lib/windowLayout.ts";

const desktop = { width: 1280, height: 654 };
function apply(state: WindowManagerState, ...actions: WindowAction[]) {
  return actions.reduce(toolWindowsReducer, state);
}
const open = (id: string): WindowAction => ({ type: "open", id, title: id, size: { width: 720, height: 540 } });
const rect = (state: WindowManagerState, id: string) => {
  const window = state.windows.find(item => item.id === id)!;
  return { x: window.x, y: window.y, width: window.width, height: window.height };
};
function assertInside(state: WindowManagerState) {
  for (const window of state.windows) {
    assert.ok(window.x >= 0 && window.y >= 0, "title starts within the workspace");
    assert.ok(window.x + window.width <= state.bounds.width, "right edge is reachable");
    assert.ok(window.y + window.height <= state.bounds.height, "footer fits below the title");
  }
}

test("reopening one logical tool restores its retained geometry without duplicate windows", () => {
  let state = apply(createWindowManager(desktop), open("vector.buffer"), { type: "move", id: "vector.buffer", x: 300, y: 80 }, { type: "resize", id: "vector.buffer", width: 680, height: 500 });
  const previous = rect(state, "vector.buffer");
  state = apply(state, { type: "close", id: "vector.buffer" }, { ...open("vector.buffer"), title: "缓冲区", size: { width: 1000, height: 600 } });
  assert.equal(state.windows.length, 1);
  assert.equal(state.windows[0].title, "缓冲区");
  assert.equal(state.windows[0].open, true);
  assert.equal(state.activeId, "vector.buffer");
  assert.deepEqual(rect(state, "vector.buffer"), previous);
});

test("minimizing the active window activates the remaining visible top window and restore raises it", () => {
  let state = apply(createWindowManager(desktop), open("a"), open("b"), open("c"), { type: "activate", id: "b" }, { type: "minimize", id: "b" });
  assert.equal(state.activeId, "c");
  assert.equal(state.windows.find(window => window.id === "b")!.minimized, true);
  state = apply(state, { type: "restore", id: "b" });
  assert.equal(state.activeId, "b");
  assert.equal(state.windows.find(window => window.id === "b")!.minimized, false);
  assert.equal(state.windows.find(window => window.id === "b")!.z, Math.max(...state.windows.map(window => window.z)));
  state = apply(state, { type: "close", id: "b" }, { type: "close", id: "c" }, { type: "close", id: "a" });
  assert.equal(state.activeId, null);
});

test("reopening a minimized window clears minimization and preserves the other tools", () => {
  let state = apply(createWindowManager(desktop), open("query"), open("buffer"), { type: "minimize", id: "query" });
  const buffer = rect(state, "buffer");
  state = apply(state, open("query"));
  assert.equal(state.windows.length, 2);
  assert.equal(state.windows.find(window => window.id === "query")!.minimized, false);
  assert.equal(state.activeId, "query");
  assert.deepEqual(rect(state, "buffer"), buffer);
});

test("moving keeps the full title, body, and footer inside bounds", () => {
  const state = apply(createWindowManager(desktop), open("tool"), { type: "move", id: "tool", x: 99999, y: -99999 });
  assert.deepEqual(rect(state, "tool"), { x: 560, y: 0, width: 720, height: 540 });
  assertInside(state);
});

test("southeast resize stops at viewport edges without moving the top-left anchor", () => {
  let state = apply(createWindowManager(desktop), open("tool"), { type: "move", id: "tool", x: 200, y: 50 }, { type: "resize", id: "tool", width: 99999, height: 99999 });
  assert.deepEqual(rect(state, "tool"), { x: 200, y: 50, width: 1080, height: 604 });
  state = apply(state, { type: "resize", id: "tool", width: 1, height: 1 });
  assert.ok(state.windows[0].width >= 320 && state.windows[0].height >= 240);
  assert.equal(state.windows[0].x, 200);
  assert.equal(state.windows[0].y, 50);
  assertInside(state);
});

test("workspace shrink clamps both visible and retained closed windows, including viewports below minimum size", () => {
  let state = apply(createWindowManager(desktop), open("a"), open("b"), { type: "close", id: "b" }, { type: "bounds", bounds: { width: 250, height: 180 } });
  assertInside(state);
  for (const window of state.windows) assert.deepEqual(rect(state, window.id), { x: 0, y: 0, width: 250, height: 180 });
  state = apply(state, open("b"));
  assertInside(state);
  assert.equal(state.windows.length, 2);
});

test("maximization is scoped to workspace and restores the saved normal rectangle", () => {
  let state = apply(createWindowManager(desktop), open("tool"), { type: "move", id: "tool", x: 190, y: 60 });
  const previous = rect(state, "tool");
  state = apply(state, { type: "toggleMaximize", id: "tool" });
  assert.deepEqual(rect(state, "tool"), { x: 0, y: 0, ...desktop });
  state = apply(state, { type: "move", id: "tool", x: 5, y: 10 }, { type: "resize", id: "tool", width: 450, height: 350 });
  assert.deepEqual(rect(state, "tool"), { x: 0, y: 0, ...desktop });
  state = apply(state, { type: "toggleMaximize", id: "tool" });
  assert.deepEqual(rect(state, "tool"), previous);
  assert.equal(state.windows[0].maximized, false);
});

test("a maximized window and its restore rectangle both adapt when the workspace shrinks", () => {
  let state = apply(createWindowManager(desktop), open("tool"), { type: "toggleMaximize", id: "tool" }, { type: "bounds", bounds: { width: 480, height: 310 } });
  assert.deepEqual(rect(state, "tool"), { x: 0, y: 0, width: 480, height: 310 });
  state = apply(state, { type: "minimize", id: "tool" }, { type: "restore", id: "tool" });
  assert.equal(state.windows[0].maximized, true);
  state = apply(state, { type: "toggleMaximize", id: "tool" });
  assertInside(state);
  assert.equal(state.windows[0].maximized, false);
});

test("many activations normalize layers and hidden windows cannot become active", () => {
  let state = apply(createWindowManager(desktop), open("a"), open("b"), open("c"));
  state = { ...state, windows: state.windows.map((window, index) => ({ ...window, z: Number.MAX_SAFE_INTEGER - 3 + index })) };
  for (let index = 0; index < 1000; index++) state = apply(state, { type: "activate", id: index % 2 ? "a" : "b" });
  assert.deepEqual(state.windows.map(window => window.z).sort(), [1, 2, 3]);
  assert.equal(state.windows.find(window => window.id === state.activeId)!.z, 3);
  state = apply(state, { type: "close", id: "a" });
  const activeId = state.activeId;
  state = apply(state, { type: "activate", id: "a" }, { type: "activate", id: "unknown" });
  assert.equal(state.activeId, activeId);
});

test("invalid geometry remains finite and reset clears retained state", () => {
  const safe = clampWindowRect({ x: NaN, y: Infinity, width: Infinity, height: NaN }, desktop);
  assert.ok(Object.values(safe).every(Number.isFinite));
  let state = apply(createWindowManager(desktop), open("tool"), { type: "toggleMaximize", id: "tool" }, { type: "reset" });
  assert.deepEqual(state.windows, []);
  assert.equal(state.activeId, null);
  assert.deepEqual(state.restoreRects, {});
  assert.deepEqual(state.bounds, desktop);
});
