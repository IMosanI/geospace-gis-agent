import test from 'node:test';
import assert from 'node:assert/strict';
import { clampPanelSize, DEFAULT_PANEL_LAYOUT, fitPanelLayout, loadPanelLayout, MIN_MAP_HEIGHT, MIN_MAP_WIDTH, normalizePanelLayout, panelBounds, panelKeyboardSize, panelPointerSize, PANEL_LAYOUT_KEY, PANEL_LIMITS, PANEL_SEPARATOR_SIZE, savePanelLayout } from '../src/workbench/panelLayout.mjs';

test('panel dimensions clamp corrupt and oversized values, including a viewport smaller than the nominal minimum', () => {
  assert.equal(clampPanelSize(999, 160, 480), 480);
  assert.equal(clampPanelSize(-1, 160, 480), 160);
  assert.equal(clampPanelSize(NaN, 160, 480, 232), 232);
  assert.equal(clampPanelSize('300', 160, 480, 232), 232);
  assert.equal(clampPanelSize(250.6, 160, 480), 251);
  assert.deepEqual(panelBounds(100, 80), { min: 80, max: 80 });
  assert.equal(clampPanelSize(230, 100, 80), 80);
});

test('pointer directions expand the left side on rightward movement and expand right/table panels on the reversed axis', () => {
  assert.equal(panelPointerSize(232, 20, 160, 480), 252);
  assert.equal(panelPointerSize(288, 20, 200, 560, -1), 268);
  assert.equal(panelPointerSize(230, -20, 100, 640, -1), 250);
  assert.equal(panelPointerSize(230, 1000, 100, 640, -1), 100);
  assert.equal(panelPointerSize(230, Infinity, 100, 640), 230);
});

test('keyboard controls follow the physical axis and direction; Home/End always select numeric bounds', () => {
  const horizontal = { axis: 'horizontal', min: 160, max: 480 };
  assert.equal(panelKeyboardSize(232, 'ArrowRight', horizontal), 233);
  assert.equal(panelKeyboardSize(232, 'ArrowLeft', { ...horizontal, shiftKey: true }), 222);
  assert.equal(panelKeyboardSize(232, 'ArrowRight', { ...horizontal, direction: -1 }), 231);
  assert.equal(panelKeyboardSize(232, 'ArrowUp', horizontal), null);
  assert.equal(panelKeyboardSize(232, 'Home', { ...horizontal, direction: -1 }), 160);
  assert.equal(panelKeyboardSize(232, 'End', horizontal), 480);
  const table = { axis: 'vertical', min: 100, max: 640, direction: -1 };
  assert.equal(panelKeyboardSize(230, 'ArrowUp', table), 231);
  assert.equal(panelKeyboardSize(100, 'ArrowDown', table), 100);
  assert.equal(panelKeyboardSize(230, 'Escape', table), null);
});

test('stored sizes and visibility survive round trips while malformed storage is safely ignored', () => {
  const values = new Map(), storage = { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) };
  const desired = { ...DEFAULT_PANEL_LAYOUT, leftWidth: 310, rightVisible: false, tableVisible: true, tableHeight: 360 };
  assert.equal(savePanelLayout(desired, storage), true);
  assert.deepEqual(loadPanelLayout(storage), desired);
  values.set(PANEL_LAYOUT_KEY, JSON.stringify({ leftWidth: -1, rightWidth: 99999, tableHeight: '300', leftVisible: 'false', rightVisible: false, tableVisible: true, unknown: 'ignored' }));
  assert.deepEqual(loadPanelLayout(storage), { ...DEFAULT_PANEL_LAYOUT, leftWidth: PANEL_LIMITS.leftWidth.min, rightWidth: PANEL_LIMITS.rightWidth.max, rightVisible: false, tableVisible: true });
  for (const invalid of ['bad JSON', '[]', 'null', '123']) { values.set(PANEL_LAYOUT_KEY, invalid); assert.deepEqual(loadPanelLayout(storage), DEFAULT_PANEL_LAYOUT); }
  assert.deepEqual(loadPanelLayout({ getItem: () => { throw new Error('blocked'); } }), DEFAULT_PANEL_LAYOUT);
  assert.equal(savePanelLayout(desired, { setItem: () => { throw new Error('quota'); } }), false);
  assert.deepEqual(normalizePanelLayout({ leftWidth: Infinity, tableHeight: null }), DEFAULT_PANEL_LAYOUT);
});

function remainingMapWidth(layout, width) {
  return width - (layout.leftVisible ? layout.leftWidth + PANEL_SEPARATOR_SIZE : 0) - (layout.rightVisible ? layout.rightWidth + PANEL_SEPARATOR_SIZE : 0);
}

test('viewport fitting reserves map space and temporarily hides panels without modifying saved preferences', () => {
  const desired = { ...DEFAULT_PANEL_LAYOUT, leftWidth: 480, rightWidth: 560, rightVisible: true, tableVisible: true, tableHeight: 640 };
  const fit = fitPanelLayout(desired, 800, 600);
  assert.ok(fit.leftVisible && fit.rightVisible);
  assert.ok(remainingMapWidth(fit, 800) >= MIN_MAP_WIDTH);
  assert.ok(fit.leftWidth >= PANEL_LIMITS.leftWidth.min && fit.rightWidth >= PANEL_LIMITS.rightWidth.min);
  assert.equal(fit.tableHeight, 600 - MIN_MAP_HEIGHT - PANEL_SEPARATOR_SIZE);
  const narrow = fitPanelLayout(desired, 500, 200);
  assert.equal(narrow.rightVisible, false);
  assert.equal(narrow.leftVisible, true);
  assert.equal(narrow.tableVisible, false);
  assert.ok(remainingMapWidth(narrow, 500) >= MIN_MAP_WIDTH);
  const tiny = fitPanelLayout(desired, 200, 100);
  assert.equal(tiny.leftVisible, false);
  assert.equal(tiny.rightVisible, false);
  assert.equal(remainingMapWidth(tiny, 200), 200);
  assert.deepEqual(fitPanelLayout(desired, 1600, 1000), desired);
  assert.equal(desired.leftWidth, 480);
  assert.equal(desired.rightVisible, true);
  assert.deepEqual(fitPanelLayout(desired, 0), desired);
});

test('hidden sidebar widths consume no map budget and explicit table visibility is preserved on roomy viewports', () => {
  const hidden = { ...DEFAULT_PANEL_LAYOUT, leftVisible: false, rightVisible: false, tableVisible: false };
  const fitted = fitPanelLayout(hidden, 300, 200);
  assert.deepEqual(fitted, hidden);
  assert.equal(remainingMapWidth(fitted, 300), 300);
  for (let width = 241; width <= 1300; width += 17) {
    const fit = fitPanelLayout({ ...DEFAULT_PANEL_LAYOUT, leftWidth: 480, rightWidth: 560, rightVisible: true }, width);
    assert.ok(remainingMapWidth(fit, width) >= MIN_MAP_WIDTH, 'viewport ' + width);
  }
});
