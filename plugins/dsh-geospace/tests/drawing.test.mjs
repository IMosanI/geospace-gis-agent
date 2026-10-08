import test from 'node:test';
import assert from 'node:assert/strict';
import { drawingCollection, drawingPayloadError, drawingPreview, drawingReducer, drawingSubmission, finishError, initialDrawing, MAX_DRAWING_BYTES, MAX_DRAWING_FEATURES } from '../src/workbench/drawing.mjs';

const reduce = (state, type, props = {}) => drawingReducer(state, { type, ...props });
const click = (state, coordinates, id = 'point-id') => reduce(state, 'click', { coordinates, id });

test('points enter the local collection with stable ids and names; invalid coordinates cannot enter', () => {
  const before = initialDrawing(), state = reduce(before, 'click', { coordinates: [114, 22], id: 'stable-id', name: '学校' });
  assert.equal(before.features.length, 0);
  assert.deepEqual(state.features[0], { type: 'Feature', id: 'stable-id', properties: { name: '学校' }, geometry: { type: 'Point', coordinates: [114, 22] } });
  for (const coordinates of [[181, 22], [114, 91], [true, 22], [Infinity, 22], [114], ['114', 22]]) assert.equal(click(state, coordinates).features.length, 1);
  assert.equal(reduce(state, 'undo').features.length, 0);
});

test('lines need two different vertices and unfinished vertices prevent mode changes', () => {
  let state = reduce(initialDrawing(), 'mode', { mode: 'LineString' });
  state = click(state, [114, 22]);
  assert.match(finishError(state), /2/);
  assert.equal(reduce(state, 'finish', { id: 'line' }).features.length, 0);
  assert.equal(reduce(state, 'mode', { mode: 'Polygon' }).mode, 'LineString');
  const repeated = click(state, [114, 22]);
  assert.match(finishError(repeated), /不同顶点/);
  state = click(state, [115, 23]);
  state = reduce(state, 'finish', { id: 'line', name: '路线' });
  assert.deepEqual(state.features[0].geometry, { type: 'LineString', coordinates: [[114, 22], [115, 23]] });
  const undone = reduce(state, 'undo');
  assert.equal(undone.features.length, 0);
  assert.deepEqual(undone.vertices, [[114, 22], [115, 23]]);
  assert.deepEqual(reduce(undone, 'undo').vertices, [[114, 22]]);
});

test('polygon completion requires a nondegenerate ring and closes it exactly at the first vertex', () => {
  let state = reduce(initialDrawing(), 'mode', { mode: 'Polygon' });
  state = click(click(state, [114, 22]), [115, 22]);
  assert.match(finishError(state), /3/);
  assert.match(finishError(click(state, [116, 22])), /零面积/);
  state = click(state, [115, 23]);
  const completed = reduce(state, 'finish', { id: 'polygon' });
  assert.deepEqual(completed.features[0].geometry, { type: 'Polygon', coordinates: [[[114, 22], [115, 22], [115, 23], [114, 22]]] });
  assert.equal(state.vertices.length, 3);
  assert.equal(completed.vertices.length, 0);
  assert.deepEqual(reduce(completed, 'undo').vertices, state.vertices);
});

test('cancel and clear are undoable across mode changes and restore original feature ids', () => {
  const point = click(initialDrawing(), [114, 22], 'original-id');
  let state = reduce(point, 'mode', { mode: 'Polygon' });
  state = click(state, [115, 22]);
  const cancelled = reduce(state, 'cancel');
  assert.equal(cancelled.vertices.length, 0);
  const changed = reduce(cancelled, 'mode', { mode: 'Point' });
  const restored = reduce(changed, 'undo');
  assert.equal(restored.mode, 'Polygon');
  assert.deepEqual(restored.vertices, [[115, 22]]);
  const cleared = reduce(restored, 'clear');
  assert.equal(cleared.features.length, 0);
  assert.equal(cleared.vertices.length, 0);
  const undoClear = reduce(cleared, 'undo');
  assert.deepEqual(undoClear.features, restored.features);
  assert.equal(undoClear.features[0].id, 'original-id');
  assert.deepEqual(undoClear.vertices, restored.vertices);
});

test('previews mark draft geometry and never promote unfinished polygons into saved features', () => {
  assert.equal(drawingPreview(initialDrawing()), null);
  let state = click(initialDrawing(), [114, 22], 'completed');
  state = reduce(state, 'mode', { mode: 'Polygon' });
  state = click(click(state, [115, 22]), [115, 23]);
  const preview = drawingPreview(state), collection = drawingCollection(state);
  assert.equal(preview.metadata.status, 'drawing_preview');
  assert.ok(preview.features.every(feature => feature.properties.draft));
  assert.equal(preview.features.filter(feature => feature.properties.unfinished && feature.geometry.type === 'LineString').length, 1);
  assert.equal(preview.features.filter(feature => feature.geometry.type === 'Polygon').length, 0);
  assert.equal(collection.features.length, 1);
  assert.equal(collection.features[0].properties.draft, undefined);
});

test('failed retry keeps its request key; changed submitted content or project requires a new key', () => {
  const payload = { name: '绘制图层', geojson: drawingCollection(click(initialDrawing(), [114, 22])) };
  let keys = 0;
  const key = () => 'key-' + ++keys;
  const first = drawingSubmission(null, payload, key, 'project-a');
  assert.equal(first.request_key, 'key-1');
  assert.equal(drawingSubmission(first, JSON.parse(JSON.stringify(payload)), key, 'project-a'), first);
  assert.equal(keys, 1);
  const renamed = drawingSubmission(first, { ...payload, name: '新图层' }, key, 'project-a');
  assert.equal(renamed.request_key, 'key-2');
  const moved = drawingSubmission(renamed, { ...payload, name: '新图层' }, key, 'project-b');
  assert.equal(moved.request_key, 'key-3');
});

test('drawing feature and UTF-8 request-size limits prevent impossible saves', () => {
  let state = initialDrawing();
  for (let index = 0; index < MAX_DRAWING_FEATURES; index++) state = click(state, [114, 22], 'point-' + index);
  assert.equal(state.features.length, 1000);
  assert.equal(click(state, [115, 23], 'too-many').features.length, 1000);
  assert.match(click(state, [115, 23], 'too-many').error, /1000/);
  const payload = { name: '地图', geojson: drawingCollection(state) };
  assert.equal(drawingPayloadError(payload), '');
  assert.notEqual(drawingPayloadError({ ...payload, name: ' ' }), '');
  assert.notEqual(drawingPayloadError({ ...payload, geojson: { type: 'FeatureCollection', features: [] } }), '');
  const oversized = { name: '地图', geojson: { type: 'FeatureCollection', features: [{ type: 'Feature', id: 'large', properties: { name: '字'.repeat(Math.ceil(MAX_DRAWING_BYTES / 3)) }, geometry: { type: 'Point', coordinates: [114, 22] } }] } };
  assert.match(drawingPayloadError(oversized), /1 MiB/);
});

test('continuous drawing edges cannot cross the date line, including polygon closure; global independent points remain valid', () => {
  for (const mode of ['LineString', 'Polygon']) {
    const started = click(reduce(initialDrawing(), 'mode', { mode }), [170, 10]);
    const refused = click(started, [-170, 12]);
    assert.match(refused.error, /跨日期线请分开绘制/);
    assert.deepEqual(refused.vertices, [[170, 10]]);
    assert.equal(refused.history.length, started.history.length);
  }
  let polygon = reduce(initialDrawing(), 'mode', { mode: 'Polygon' });
  polygon = click(click(click(polygon, [-170, 0]), [0, 0]), [170, 10]);
  assert.equal(polygon.vertices.length, 3);
  assert.match(finishError(polygon), /跨日期线请分开绘制/);
  assert.equal(reduce(polygon, 'finish', { id: 'invalid-ring' }).features.length, 0);
  const points = click(click(initialDrawing(), [170, 10], 'east'), [-170, 12], 'west');
  assert.equal(points.features.length, 2);
  assert.equal(points.error, '');
  let boundary = reduce(initialDrawing(), 'mode', { mode: 'LineString' });
  boundary = click(click(boundary, [-170, 10]), [10, 12]);
  assert.equal(finishError(boundary), '');
});

test('small noncollinear geographic polygons remain valid after origin translation', () => {
  const state = { ...initialDrawing(), mode: 'Polygon', vertices: [[114,22],[114.0000001,22],[114,22.0000001]] };
  assert.equal(finishError(state), '');
  const completed = drawingReducer(state, { type: 'finish', id: 'small', name: 'small' });
  assert.equal(completed.features.length, 1);
  assert.equal(completed.features[0].geometry.coordinates[0].length, 4);
  assert.ok(finishError({ ...state, vertices: [[114,22],[114.0000001,22],[114.0000002,22]] }));
});
