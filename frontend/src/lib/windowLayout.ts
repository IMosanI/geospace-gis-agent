export type WindowId = string;
export type WindowBounds = { width: number; height: number };
export type ToolWindowState = {
  id: WindowId;
  title: string;
  x: number;
  y: number;
  width: number;
  height: number;
  open: boolean;
  minimized: boolean;
  maximized: boolean;
  z: number;
};
export type WindowRect = Pick<ToolWindowState, "x" | "y" | "width" | "height">;
export type WindowManagerState = {
  windows: ToolWindowState[];
  activeId: WindowId | null;
  bounds: WindowBounds;
  restoreRects: Record<WindowId, WindowRect>;
};
export type WindowAction =
  | { type: "open"; id: WindowId; title: string; size?: WindowBounds }
  | { type: "close" | "minimize" | "restore" | "toggleMaximize" | "activate"; id: WindowId }
  | { type: "move"; id: WindowId; x: number; y: number }
  | { type: "resize"; id: WindowId; width: number; height: number }
  | { type: "bounds"; bounds: WindowBounds }
  | { type: "reset" };

const MIN_WIDTH = 320;
const MIN_HEIGHT = 240;
const DEFAULT_SIZE = { width: 720, height: 560 };
const finite = (value: number, fallback: number) => Number.isFinite(value) ? value : fallback;

export function normalizeBounds(bounds: WindowBounds): WindowBounds {
  return { width: Math.max(0, finite(bounds.width, 0)), height: Math.max(0, finite(bounds.height, 0)) };
}

/** Keep the whole window, including its title and execution area, in the workspace. */
export function clampWindowRect(rect: WindowRect, rawBounds: WindowBounds): WindowRect {
  const bounds = normalizeBounds(rawBounds);
  const width = Math.min(bounds.width, Math.max(Math.min(MIN_WIDTH, bounds.width), finite(rect.width, MIN_WIDTH)));
  const height = Math.min(bounds.height, Math.max(Math.min(MIN_HEIGHT, bounds.height), finite(rect.height, MIN_HEIGHT)));
  return {
    x: Math.max(0, Math.min(bounds.width - width, finite(rect.x, 0))),
    y: Math.max(0, Math.min(bounds.height - height, finite(rect.y, 0))),
    width,
    height,
  };
}

export function createWindowManager(bounds: WindowBounds): WindowManagerState {
  return { windows: [], activeId: null, bounds: normalizeBounds(bounds), restoreRects: {} };
}

const visible = (window: ToolWindowState) => window.open && !window.minimized;
const topVisible = (windows: ToolWindowState[]) =>
  windows.filter(visible).sort((a, b) => b.z - a.z)[0]?.id ?? null;

function activateWindow(state: WindowManagerState, id: WindowId): WindowManagerState {
  if (!state.windows.some(window => window.id === id && visible(window))) return state;
  // Re-rank on every activation: long sessions never accumulate huge z-index values.
  const ordered = [...state.windows].sort((a, b) => a.z - b.z);
  const ids = ordered.filter(window => window.id !== id).map(window => window.id);
  ids.push(id);
  const ranks = new Map(ids.map((windowId, index) => [windowId, index + 1]));
  return { ...state, activeId: id, windows: state.windows.map(window => ({ ...window, z: ranks.get(window.id)! })) };
}

export function toolWindowsReducer(state: WindowManagerState, action: WindowAction): WindowManagerState {
  if (action.type === "reset") return createWindowManager(state.bounds);
  if (action.type === "bounds") {
    const bounds = normalizeBounds(action.bounds);
    const restoreRects = Object.fromEntries(Object.entries(state.restoreRects).map(([id, rect]) => [id, clampWindowRect(rect, bounds)]));
    return {
      ...state, bounds, restoreRects,
      windows: state.windows.map(window => ({
        ...window,
        ...(window.maximized ? { x: 0, y: 0, ...bounds } : clampWindowRect(window, bounds)),
      })),
    };
  }
  if (action.type === "open") {
    const existing = state.windows.find(window => window.id === action.id);
    const count = state.windows.length;
    const window: ToolWindowState = existing
      ? { ...existing, title: action.title, open: true, minimized: false }
      : {
          id: action.id, title: action.title,
          ...clampWindowRect({ x: 24 + (count % 7) * 28, y: 20 + (count % 7) * 28, ...(action.size ?? DEFAULT_SIZE) }, state.bounds),
          open: true, minimized: false, maximized: false, z: count + 1,
        };
    return activateWindow({ ...state, windows: existing ? state.windows.map(item => item.id === action.id ? window : item) : [...state.windows, window] }, action.id);
  }
  if (action.type === "activate") return activateWindow(state, action.id);
  const target = state.windows.find(window => window.id === action.id);
  if (!target) return state;
  let updated = target;
  let restoreRects = state.restoreRects;
  switch (action.type) {
    case "close": updated = { ...target, open: false }; break;
    case "minimize": updated = { ...target, minimized: true }; break;
    case "restore": updated = { ...target, open: true, minimized: false }; break;
    case "move":
      if (target.maximized) return state;
      updated = { ...target, ...clampWindowRect({ ...target, x: action.x, y: action.y }, state.bounds) };
      break;
    case "resize":
      if (target.maximized) return state;
      // Southeast resize preserves the top-left anchor and stops at workspace edges.
      updated = { ...target, ...clampWindowRect({ ...target, width: Math.min(action.width, state.bounds.width - target.x), height: Math.min(action.height, state.bounds.height - target.y) }, state.bounds) };
      break;
    case "toggleMaximize": {
      if (target.maximized) {
        updated = { ...target, ...clampWindowRect(restoreRects[target.id] ?? target, state.bounds), maximized: false };
        restoreRects = { ...restoreRects };
        delete restoreRects[target.id];
      } else {
        const { x, y, width, height } = target;
        restoreRects = { ...restoreRects, [target.id]: { x, y, width, height } };
        updated = { ...target, x: 0, y: 0, ...state.bounds, maximized: true };
      }
      break;
    }
  }
  const windows = state.windows.map(window => window.id === target.id ? updated : window);
  const next = { ...state, windows, restoreRects, activeId: state.activeId === target.id && !visible(updated) ? topVisible(windows) : state.activeId };
  return action.type === "restore" || action.type === "toggleMaximize" ? activateWindow(next, target.id) : next;
}
