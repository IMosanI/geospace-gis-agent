export const PANEL_LAYOUT_KEY = 'geospace-panel-layout-v1';
export const PANEL_SEPARATOR_SIZE = 8;
export const MIN_MAP_WIDTH = 240;
export const MIN_MAP_HEIGHT = 120;
export const PANEL_LIMITS = Object.freeze({ leftWidth: { min: 160, max: 480 }, rightWidth: { min: 200, max: 560 }, tableHeight: { min: 100, max: 640 } });
export const DEFAULT_PANEL_LAYOUT = Object.freeze({ leftWidth: 224, rightWidth: 320, tableHeight: 230, leftVisible: true, rightVisible: false, tableVisible: false });

export function panelBounds(min, max) {
  const lower = Number.isFinite(min) ? Math.max(0, Math.ceil(min)) : 0;
  const upper = Number.isFinite(max) ? Math.max(0, Math.floor(max)) : lower;
  return { min: Math.min(lower, upper), max: upper };
}

export function clampPanelSize(value, min, max, fallback = min) {
  const bounds = panelBounds(min, max);
  const number = Number.isFinite(value) ? value : Number.isFinite(fallback) ? fallback : bounds.min;
  return Math.max(bounds.min, Math.min(bounds.max, Math.round(number)));
}

export function panelPointerSize(value, delta, min, max, direction = 1) {
  return clampPanelSize(value + (Number.isFinite(delta) ? delta : 0) * (direction === -1 ? -1 : 1), min, max);
}

export function panelKeyboardSize(value, key, { axis, min, max, direction = 1, shiftKey = false }) {
  const bounds = panelBounds(min, max);
  if (key === 'Home') return bounds.min;
  if (key === 'End') return bounds.max;
  const decrease = axis === 'horizontal' ? 'ArrowLeft' : 'ArrowUp', increase = axis === 'horizontal' ? 'ArrowRight' : 'ArrowDown';
  if (key !== decrease && key !== increase) return null;
  const delta = (key === increase ? 1 : -1) * (shiftKey ? 10 : 1);
  return panelPointerSize(value, delta, min, max, direction);
}

export function normalizePanelLayout(value) {
  const input = value && typeof value === 'object' && !Array.isArray(value) ? value : {};
  const layout = { ...DEFAULT_PANEL_LAYOUT };
  for (const key of ['leftWidth', 'rightWidth', 'tableHeight']) layout[key] = clampPanelSize(input[key], PANEL_LIMITS[key].min, PANEL_LIMITS[key].max, DEFAULT_PANEL_LAYOUT[key]);
  for (const key of ['leftVisible', 'rightVisible', 'tableVisible']) if (typeof input[key] === 'boolean') layout[key] = input[key];
  return layout;
}

function browserStorage() {
  try { return typeof window === 'undefined' ? undefined : window.localStorage; }
  catch { return undefined; }
}

export function loadPanelLayout(storage = browserStorage(), key = PANEL_LAYOUT_KEY) {
  try { return normalizePanelLayout(JSON.parse(storage?.getItem(key) || 'null')); }
  catch { return { ...DEFAULT_PANEL_LAYOUT }; }
}

export function savePanelLayout(layout, storage = browserStorage(), key = PANEL_LAYOUT_KEY) {
  if (!storage) return false;
  try { storage.setItem(key, JSON.stringify(normalizePanelLayout(layout))); return true; }
  catch { return false; }
}

// Fit is temporary: persist the desired layout, not this viewport-dependent result.
// Height is the available map + table area, excluding navigation and status bars.
export function fitPanelLayout(value, containerWidth, containerHeight) {
  const layout = normalizePanelLayout(value);
  if (Number.isFinite(containerWidth) && containerWidth > 0) {
    const width = Math.floor(containerWidth), reserve = Math.min(MIN_MAP_WIDTH, width);
    const visible = () => ['left', 'right'].filter(side => layout[side + 'Visible']);
    const minimum = () => visible().reduce((sum, side) => sum + PANEL_LIMITS[side + 'Width'].min + PANEL_SEPARATOR_SIZE, 0);
    for (const side of ['right', 'left']) if (minimum() > width - reserve) layout[side + 'Visible'] = false;
    const sides = visible(), budget = width - reserve - sides.length * PANEL_SEPARATOR_SIZE;
    const requested = sides.reduce((sum, side) => sum + layout[side + 'Width'], 0);
    if (requested > budget) {
      const spare = budget - sides.reduce((sum, side) => sum + PANEL_LIMITS[side + 'Width'].min, 0);
      const growth = sides.reduce((sum, side) => sum + layout[side + 'Width'] - PANEL_LIMITS[side + 'Width'].min, 0);
      for (const side of sides) {
        const key = side + 'Width', minimumWidth = PANEL_LIMITS[key].min;
        layout[key] = minimumWidth + Math.floor(growth ? spare * (layout[key] - minimumWidth) / growth : 0);
      }
    }
  }
  if (layout.tableVisible && Number.isFinite(containerHeight) && containerHeight > 0) {
    const maximum = Math.floor(containerHeight) - Math.min(MIN_MAP_HEIGHT, Math.floor(containerHeight)) - PANEL_SEPARATOR_SIZE;
    if (maximum < PANEL_LIMITS.tableHeight.min) layout.tableVisible = false;
    else layout.tableHeight = Math.min(layout.tableHeight, maximum);
  }
  return layout;
}
