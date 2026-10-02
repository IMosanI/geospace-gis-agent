import { useEffect, useId, useRef } from "react";
import type { KeyboardEvent, PointerEvent as ReactPointerEvent, ReactNode } from "react";
import { Maximize2, Minimize2, Minus, X } from "lucide-react";
import type { ToolWindowState } from "../lib/windowLayout";

export type ToolWindowProps = {
  state: ToolWindowState;
  onActivate: () => void;
  onClose: () => void;
  onMinimize: () => void;
  onMaximize: () => void;
  onMove: (x: number, y: number) => void;
  onResize: (width: number, height: number) => void;
  children: ReactNode;
};

export function ToolWindow({ state, onActivate, onClose, onMinimize, onMaximize, onMove, onResize, children }: ToolWindowProps) {
  const root = useRef<HTMLElement>(null);
  const manipulationCleanup = useRef<(() => void) | null>(null);
  const titleId = useId();
  const moveHelpId = useId();
  const resizeHelpId = useId();
  const shown = state.open && !state.minimized;

  useEffect(() => {
    if (shown) root.current?.focus({ preventScroll: true });
    return () => manipulationCleanup.current?.();
  }, [shown]);
  useEffect(() => {
    if (state.maximized) manipulationCleanup.current?.();
  }, [state.maximized]);

  const startManipulation = (event: ReactPointerEvent<HTMLButtonElement>, operation: "move" | "resize") => {
    if (event.button !== 0 || state.maximized) return;
    event.preventDefault();
    event.currentTarget.focus({ preventScroll: true });
    manipulationCleanup.current?.();
    const handle = event.currentTarget;
    const pointerId = event.pointerId;
    const startX = event.clientX;
    const startY = event.clientY;
    const { x, y, width, height } = state;
    handle.setPointerCapture(pointerId);
    root.current?.classList.add("tool-window-manipulating");
    const move = (next: PointerEvent) => {
      if (next.pointerId !== pointerId) return;
      next.preventDefault();
      if (operation === "move") onMove(x + next.clientX - startX, y + next.clientY - startY);
      else onResize(width + next.clientX - startX, height + next.clientY - startY);
    };
    const stop = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      window.removeEventListener("blur", stop);
      handle.removeEventListener("lostpointercapture", stop);
      manipulationCleanup.current = null;
      root.current?.classList.remove("tool-window-manipulating");
      if (handle.hasPointerCapture(pointerId)) handle.releasePointerCapture(pointerId);
    };
    const end = (next: PointerEvent) => { if (next.pointerId === pointerId) stop(); };
    manipulationCleanup.current = stop;
    window.addEventListener("pointermove", move, { passive: false });
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    window.addEventListener("blur", stop);
    handle.addEventListener("lostpointercapture", stop);
  };

  const keyboardManipulation = (event: KeyboardEvent<HTMLButtonElement>, operation: "move" | "resize") => {
    if (state.maximized) return;
    const delta = event.shiftKey ? 40 : 10;
    const dx = event.key === "ArrowLeft" ? -delta : event.key === "ArrowRight" ? delta : 0;
    const dy = event.key === "ArrowUp" ? -delta : event.key === "ArrowDown" ? delta : 0;
    if (!dx && !dy) return;
    event.preventDefault();
    if (operation === "move") onMove(state.x + dx, state.y + dy);
    else onResize(state.width + dx, state.height + dy);
  };

  if (!shown) return null;
  return (
    <section
      ref={root}
      className={"tool-window" + (state.maximized ? " maximized" : "")}
      data-tool-window-id={state.id}
      role="dialog"
      aria-modal={false}
      aria-labelledby={titleId}
      tabIndex={-1}
      style={{ left: state.x, top: state.y, width: state.width, height: state.height, zIndex: state.z }}
      onPointerDownCapture={onActivate}
      onFocusCapture={onActivate}
    >
      <header className="tool-window-heading">
        <button
          className="tool-window-title-grip"
          aria-label={"移动" + state.title}
          aria-describedby={moveHelpId}
          aria-disabled={state.maximized}
          title={state.maximized ? state.title : "拖动标题移动；方向键移动；Shift 加速"}
          onPointerDown={event => startManipulation(event, "move")}
          onKeyDown={event => keyboardManipulation(event, "move")}
          onDoubleClick={onMaximize}
        >
          <span className="tool-window-title" id={titleId}>{state.title}</span>
          <span className="tool-window-grip-mark" aria-hidden="true">···</span>
        </button>
        <div className="tool-window-controls">
          <button className="tool-window-control" aria-label={"最小化" + state.title} title="最小化" onClick={onMinimize}><Minus size={14} /></button>
          <button className="tool-window-control" aria-label={(state.maximized ? "还原" : "最大化") + state.title} title={state.maximized ? "还原" : "最大化"} onClick={onMaximize}>{state.maximized ? <Minimize2 size={13} /> : <Maximize2 size={13} />}</button>
          <button className="tool-window-control" aria-label={"关闭" + state.title} title="关闭" onClick={onClose}><X size={15} /></button>
        </div>
      </header>
      <span className="tool-window-instructions" id={moveHelpId}>方向键移动窗口，按住 Shift 加速。双击标题切换最大化。</span>
      <span className="tool-window-instructions" id={resizeHelpId}>方向键调整窗口宽高，按住 Shift 加速。</span>
      <div className="tool-window-body">{children}</div>
      {!state.maximized && (
        <button
          className="tool-window-resize"
          aria-label={"调整" + state.title + "大小"}
          aria-describedby={resizeHelpId}
          title="拖动调整大小；方向键调整宽高"
          onPointerDown={event => startManipulation(event, "resize")}
          onKeyDown={event => keyboardManipulation(event, "resize")}
        ><span aria-hidden="true">◢</span></button>
      )}
    </section>
  );
}
