
import React, { useEffect, useRef } from "react";
import { clampWindow, keyboardWindowDelta, isWindowControl } from "./floatingWindow.mjs";
import {useDockedPanel} from './WorkspaceViews.tsx';

let foregroundWindow=100;

/** Shared title-bar movement across the full GIS workbench window layer. */
export function useFloatingWindow(ref: React.RefObject<HTMLElement | null>, disabled = false) {
  const docked = useDockedPanel() || disabled;
  const drag = useRef<{ id: number; x: number; y: number; left: number; top: number; header: HTMLElement } | null>(null);
  const stop = () => {
    const current = drag.current; drag.current = null;
    if (current?.header.hasPointerCapture?.(current.id)) current.header.releasePointerCapture(current.id);
  };
  const geometry = () => {
    const element = ref.current;
    if (!element || docked || element.parentElement?.hasAttribute('data-docked') || element.hasAttribute('data-workspace-panel')) return null;
    const native = element.tagName === "DIALOG";
    const container = native ? element.closest(".gs-workbench") : element.offsetParent || element.parentElement;
    const area = container?.getBoundingClientRect();
    const bounds = native
      ? { left: Math.max(0, area?.left || 0), top: Math.max(0, area?.top || 0), right: Math.min(window.innerWidth, area?.right ?? window.innerWidth), bottom: Math.min(window.innerHeight, area?.bottom ?? window.innerHeight) }
      : { left: 0, top: 0, right: (container as HTMLElement)?.clientWidth || 0, bottom: (container as HTMLElement)?.clientHeight || 0 };
    return { element, container, native, bounds, originX: native ? 0 : (area?.left || 0) + ((container as HTMLElement)?.clientLeft || 0), originY: native ? 0 : (area?.top || 0) + ((container as HTMLElement)?.clientTop || 0) };
  };
  const move = (x?: number, y?: number, freeze = false) => {
    const data = geometry(); if (!data) return;
    const { element, bounds, originX, originY, native } = data;
    if (native && !(element as HTMLDialogElement).open) return;
    element.classList.add("gs-floating-window");
    element.style.maxWidth = Math.max(0, bounds.right - bounds.left) + "px";
    element.style.maxHeight = Math.max(0, bounds.bottom - bounds.top) + "px";
    const rect = element.getBoundingClientRect();
    if (freeze && window.getComputedStyle(element).right !== "auto" && window.getComputedStyle(element).bottom !== "auto") {
      element.style.width = rect.width + "px"; element.style.height = rect.height + "px";
    }
    const position = clampWindow(x ?? rect.left - originX, y ?? rect.top - originY, rect.width, rect.height, bounds);
    Object.assign(element.style, { left: position.x + "px", top: position.y + "px", right: "auto", bottom: "auto", margin: "0" });
  };
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    if (docked || element.parentElement?.hasAttribute('data-docked') || element.hasAttribute('data-workspace-panel')) {
      element.classList.remove("gs-floating-window");
      Object.assign(element.style, { left: "", top: "", right: "", bottom: "", margin: "", maxWidth: "", maxHeight: "", zIndex: "" });
      return;
    }
    const foreground=()=>{element.style.zIndex=String(++foregroundWindow);};
    foreground();element.addEventListener('pointerdown',foreground,true);element.addEventListener('focusin',foreground);
    const resize = () => { if (!drag.current) move(undefined, undefined, true); };
    const observer = typeof window.ResizeObserver === "undefined" ? null : new window.ResizeObserver(resize);
    const container = geometry()?.container;
    if (container) observer?.observe(container); observer?.observe(element);
    const mutation = typeof window.MutationObserver === "undefined" ? null : new window.MutationObserver(resize);
    mutation?.observe(element, { attributes: true, attributeFilter: ["open"] });
    window.addEventListener("resize", resize); window.addEventListener("blur", stop);
    const frame = window.requestAnimationFrame(resize);
    return () => { window.cancelAnimationFrame(frame); stop(); observer?.disconnect(); mutation?.disconnect(); element.removeEventListener('pointerdown',foreground,true);element.removeEventListener('focusin',foreground);window.removeEventListener("resize", resize); window.removeEventListener("blur", stop); };
  }, [docked]);
  if (docked) return {};
  return {
    className: "gs-floating-header", tabIndex: 0,
    title: "拖动标题移动窗口；聚焦标题后按方向键移动，Shift 加速",
    onPointerDown(event: React.PointerEvent<HTMLElement>) {
      if (event.button !== 0 || isWindowControl(event.target)) return;
      stop(); move(undefined, undefined, true);
      const data = geometry(); if (!data) return;
      const rect = data.element.getBoundingClientRect();
      drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, left: rect.left - data.originX, top: rect.top - data.originY, header: event.currentTarget };
      event.currentTarget.setPointerCapture?.(event.pointerId); event.preventDefault();
    },
    onPointerMove(event: React.PointerEvent<HTMLElement>) {
      const current = drag.current; if (!current || current.id !== event.pointerId) return;
      move(current.left + event.clientX - current.x, current.top + event.clientY - current.y);
    },
    onPointerUp(event: React.PointerEvent<HTMLElement>) { if (drag.current?.id === event.pointerId) stop(); },
    onPointerCancel(event: React.PointerEvent<HTMLElement>) { if (drag.current?.id === event.pointerId) stop(); },
    onLostPointerCapture(event: React.PointerEvent<HTMLElement>) { if (drag.current?.id === event.pointerId) drag.current = null; },
    onKeyDown(event: React.KeyboardEvent<HTMLElement>) {
      if (event.target !== event.currentTarget || isWindowControl(event.target)) return;
      const delta = keyboardWindowDelta(event.key, event.shiftKey); if (!delta) return;
      move(undefined, undefined, true); const data = geometry(); if (!data) return;
      const rect = data.element.getBoundingClientRect();
      move(rect.left - data.originX + delta[0], rect.top - data.originY + delta[1]); event.preventDefault();
    },
  };
}
