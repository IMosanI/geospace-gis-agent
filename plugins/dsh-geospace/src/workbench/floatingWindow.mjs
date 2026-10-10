
export function clampWindow(x, y, width, height, bounds) {
  return { x: Math.min(Math.max(x, bounds.left), Math.max(bounds.left, bounds.right - width)),
    y: Math.min(Math.max(y, bounds.top), Math.max(bounds.top, bounds.bottom - height)) };
}
export function keyboardWindowDelta(key, shift = false) {
  const step = shift ? 40 : 10;
  return ({ ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] })[key] || null;
}
export function isWindowControl(target) {
  return Boolean(target?.closest?.("button,input,select,textarea,a,summary,[contenteditable],[role=button]"));
}
