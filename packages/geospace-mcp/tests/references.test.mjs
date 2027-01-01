import test from 'node:test';
import assert from 'node:assert/strict';
import {
  resolveLayer,
  resolveToolInputReferences,
  hasLayerShorthands,
  reportToCsv,
  computeFitView,
  formatToolError,
} from '../src/references.mjs';

const sampleContext = {
  id: 'proj-1',
  name: 'Test Project',
  revision: 3,
  view: { center: [116, 29], zoom: 9, basemap: 'osm', crs: 'EPSG:3857', mode: '2d' },
  layers: [
    {
      id: 'layer-a',
      name: 'MNDWI_2022',
      visible: true,
      kind: 'raster',
      availability: 'ready',
      resource: { kind: 'raster', id: 'ras-1', version: 'sha256:aaa' },
    },
    {
      id: 'layer-b',
      name: 'StudyBoundary',
      visible: true,
      kind: 'vector',
      availability: 'ready',
      resource: { kind: 'dataset', id: 'ds-1', version: 'sha256:bbb' },
    },
    {
      id: 'layer-dup-1',
      name: 'WaterMask',
      visible: true,
      kind: 'raster',
      availability: 'ready',
      resource: { kind: 'artifact', id: 'art-1', version: 'sha256:ccc' },
    },
    {
      id: 'layer-dup-2',
      name: 'WaterMask',
      visible: false,
      kind: 'raster',
      availability: 'ready',
      resource: { kind: 'artifact', id: 'art-2', version: 'sha256:ddd' },
    },
    {
      id: 'layer-wms',
      name: 'BaseWMS',
      visible: true,
      kind: 'wms',
      availability: 'ready',
      resource: { kind: 'wms', id: 'wms-1', version: 'v1' },
    },
    {
      id: 'layer-missing',
      name: 'BrokenLayer',
      visible: true,
      kind: 'raster',
      availability: 'missing',
      source_error: 'Source TIFF missing',
      resource: { kind: 'raster', id: 'ras-missing', version: 'v1' },
    },
  ],
};

test('resolveLayer resolves by ID, exact name, and case-insensitive name, and flags ambiguous/missing layers', () => {
  assert.equal(resolveLayer(sampleContext, 'layer-a').id, 'layer-a');
  assert.equal(resolveLayer(sampleContext, 'StudyBoundary').id, 'layer-b');
  assert.equal(resolveLayer(sampleContext, 'studyboundary').id, 'layer-b');
  assert.throws(() => resolveLayer(sampleContext, 'WaterMask'), /Multiple layers match/);
  assert.equal(resolveLayer(sampleContext, { layer_id: 'layer-dup-2', layer: 'WaterMask' }).id, 'layer-dup-2');
  assert.throws(() => resolveLayer(sampleContext, 'NonExistent'), /not found in project/);
});

test('resolveToolInputReferences converts nested {layer}/{layer_id} shorthands to pinned {kind, id, version}', () => {
  const input = {
    source: { layer: 'MNDWI_2022' },
    overlays: [{ layer_id: 'layer-b' }],
    rasters: [
      { alias: 'T1', band: 1, layer_id: 'layer-dup-1' },
      { alias: 'T2', band: 2, kind: 'artifact', id: 'art-explicit' },
    ],
    threshold: 0.1,
  };

  assert.equal(hasLayerShorthands(input), true);
  const { resolvedInput, resolvedBindings } = resolveToolInputReferences(input, sampleContext);

  assert.deepEqual(resolvedInput.source, { kind: 'raster', id: 'ras-1', version:'sha256:aaa' });
  assert.equal(resolvedBindings[0].resource.version,'sha256:aaa');
  assert.deepEqual(resolvedInput.overlays, [{ kind: 'dataset', id: 'ds-1', version:'sha256:bbb' }]);
  assert.deepEqual(resolvedInput.rasters, [
    { alias: 'T1', band: 1, kind: 'artifact', id: 'art-1', version:'sha256:ccc' },
    { alias: 'T2', band: 2, kind: 'artifact', id: 'art-explicit' },
  ]);
  assert.equal(resolvedBindings.length, 3);

  assert.throws(() => resolveToolInputReferences({ source: { layer: 'BaseWMS' } }, sampleContext), /display-only WMS/);
  assert.throws(() => resolveToolInputReferences({ source: { layer: 'BrokenLayer' } }, sampleContext), /unavailable/);
});

test('reportToCsv outputs UTF-8 BOM and RFC 4180 escaped cells', () => {
  const csv = reportToCsv({
    columns: ['class', 'label', 'area_km2'],
    rows: [
      { class: 1, label: '水体, "核心"', area_km2: 2450.5 },
      { class: 0, label: null, area_km2: 0 },
    ],
  });
  assert.equal(csv.startsWith('\uFEFFclass,label,area_km2\r\n'), true);
  assert.match(csv, /1,"水体, ""核心""",2450\.5/);
  assert.match(csv, /0,,0/);
});

test('computeFitView centers and calculates valid zoom preserving view fields', () => {
  const view = computeFitView([115.7, 28.4, 116.7, 29.7], { basemap: 'blank', crs: 'EPSG:4326', mode: '2d' });
  assert.equal(view.basemap, 'blank');
  assert.equal(view.crs, 'EPSG:4326');
  assert.ok(view.center[0] > 116 && view.center[0] < 116.3);
  assert.ok(view.center[1] > 28.9 && view.center[1] < 29.2);
  assert.ok(view.zoom >= 6 && view.zoom <= 11);
});

test('formatToolError adds helpful hints for common backend errors', () => {
  assert.match(formatToolError(new Error('GIS 409: project changed')).hint, /revision/i);
  assert.match(formatToolError(new Error('GIS 422: Extra inputs are not permitted')).hint, /DataRef\/RasterRef/);
});
