import { useCallback, useLayoutEffect, useReducer } from "react";
import { createWindowManager, toolWindowsReducer } from "../lib/windowLayout";
import type { WindowBounds, WindowId } from "../lib/windowLayout";
export type { WindowBounds, WindowId, ToolWindowState } from "../lib/windowLayout";

export function useToolWindows(bounds: WindowBounds) {
  const [state, dispatch] = useReducer(toolWindowsReducer, bounds, createWindowManager);
  useLayoutEffect(() => {
    dispatch({ type: "bounds", bounds: { width: bounds.width, height: bounds.height } });
  }, [bounds.width, bounds.height]);
  const open = useCallback((id: WindowId, title: string, size?: WindowBounds) => dispatch({ type: "open", id, title, size }), []);
  const close = useCallback((id: WindowId) => dispatch({ type: "close", id }), []);
  const minimize = useCallback((id: WindowId) => dispatch({ type: "minimize", id }), []);
  const restore = useCallback((id: WindowId) => dispatch({ type: "restore", id }), []);
  const toggleMaximize = useCallback((id: WindowId) => dispatch({ type: "toggleMaximize", id }), []);
  const activate = useCallback((id: WindowId) => dispatch({ type: "activate", id }), []);
  const move = useCallback((id: WindowId, x: number, y: number) => dispatch({ type: "move", id, x, y }), []);
  const resize = useCallback((id: WindowId, width: number, height: number) => dispatch({ type: "resize", id, width, height }), []);
  const reset = useCallback(() => dispatch({ type: "reset" }), []);
  return { windows: state.windows, activeId: state.activeId, open, close, minimize, restore, toggleMaximize, activate, move, resize, reset };
}
