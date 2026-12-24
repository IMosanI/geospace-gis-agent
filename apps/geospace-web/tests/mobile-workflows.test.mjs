import assert from 'node:assert/strict';
import test from 'node:test';
import {
  emptyPoint, editCoordinate, mapPoint, devicePoint, readCoordinates, makeFieldPoint,
  rasterLinks, saveViewChange, recentDeviceFix,
} from '../src/mobile-workflows.mjs';

test('mobile collection distinguishes blank coordinates from explicit zeroes, validates both bounds and requires confirmation', () => {
  const draft = emptyPoint();
  assert.equal(readCoordinates(draft), null);
  assert.throws(() => makeFieldPoint(draft, '地点', '样本', true), /WGS84/);
  for (const [lon, lat] of [['', '0'], ['  ', '0'], ['0', '\t'], ['NaN', '3'], ['0x10', '22'], ['181', '0'], ['-180.1', '0'], ['0', '-91'], ['12', '90.001']]) {
    const manual = editCoordinate(editCoordinate(draft, 'lon', lon), 'lat', lat);
    assert.equal(readCoordinates(manual), null);
    assert.throws(() => makeFieldPoint(manual, '', '', true), /WGS84/);
  }
  for (const [lon, lat] of [['0', ' 0 '], ['-180', '-90'], ['+180', '90']]) {
    const manual = editCoordinate(editCoordinate(draft, 'lon', lon), 'lat', lat);
    assert.throws(() => makeFieldPoint(manual, '', '', false), /确认/);
    const point = makeFieldPoint(manual, ' 地点 ', '观测', true);
    assert.deepEqual(point.geometry.coordinates, [Number(lon), Number(lat)]);
    assert.equal(point.properties.coordinate_source, 'manual');
    assert.equal(point.properties.accuracy_m, null);
    assert.equal(point.properties.name, '地点');
  }
});

test('GPS time and precision belong to the acquired location and never survive an edit or a map pick', () => {
  const timestamp = Date.parse('2026-01-02T03:04:05.123Z');
  const gps = devicePoint({ lon: 116.11, lat: 29.22, accuracy: 7, altitude: 18.2, provider: 'gps', timestamp });
  const measured = makeFieldPoint(gps, '河岸', '样本', false);
  assert.equal(measured.properties.coordinate_source, 'gps');
  assert.equal(measured.properties.captured_at, '2026-01-02T03:04:05.123Z');
  assert.equal(measured.properties.accuracy_m, 7);
  assert.equal(measured.properties.altitude_m, 18.2);
  assert.equal(measured.properties.location_provider, 'gps');
  const changed = editCoordinate(gps, 'lon', '115.11');
  const other = editCoordinate(gps, 'lat', '29');
  const picked = mapPoint(115.11, 29.22);
  for (const draft of [changed, other, picked]) {
    assert.throws(() => makeFieldPoint(draft, '', '', false), /确认/);
    const { properties } = makeFieldPoint(draft, '', '', true);
    assert.notEqual(properties.captured_at, measured.properties.captured_at);
    assert.equal(properties.coordinate_source, draft === picked ? 'map_pick' : 'manual');
    assert.equal(properties.accuracy_m, null);
    assert.equal(properties.altitude_m, null);
    assert.equal(properties.location_provider, null);
  }
  assert.deepEqual(makeFieldPoint(changed, '', '', true).geometry.coordinates, [115.11, 29.22]);
  for (const lon of [null, false, '', '0', 181, Infinity, NaN]) {
    assert.throws(() => devicePoint({ lon, lat: 0 }), /定位/);
  }
});

test('older native shells with no observation timestamp do not fabricate a fresh GPS fix', () => {
  for (const timestamp of [undefined, null, 0, NaN, Infinity, 1e18]) {
    const point = devicePoint({lon: 0, lat: 0, accuracy: 7, provider: 'network', timestamp});
    assert.equal(point.capturedAt, null);
    assert.throws(() => makeFieldPoint(point, '', '', false), /确认/);
    const {properties} = makeFieldPoint(point, '', '', true);
    assert.equal(properties.captured_at, null);
    assert.equal(properties.location_provider, 'network');
    assert.equal(properties.accuracy_m, 7);
    assert.ok(properties.saved_at);
  }
});

test('raster links only allow project and layer references, and distinguish original uploads from converted layers', () => {
  const layer = { id: 'layer-1', kind: 'raster', availability: 'ready' };
  const descriptor = {provenance: {kind: 'uploaded_file', storage: 'managed_original_tiff', full_resolution_analysis_supported: false}};
  const plain = '/api/geospace/download?project_id=project-1&layer_id=layer-1';
  const direct = rasterLinks('project-1', layer, descriptor);
  assert.equal(direct.original, plain + '&variant=original');
  assert.equal(direct.layer, null);
  assert.equal(direct.overBudget, true);
  const projected = {provenance: {...descriptor.provenance, storage: 'managed_projected_tiff', original_managed: true, original_id: 'hidden-id'}};
  const both = rasterLinks('project-1', layer, projected);
  assert.equal(both.original, plain + '&variant=original');
  assert.equal(both.layer, plain);
  for (const p of [{package_import: true}, {kind: 'analysis'}, {storage: 'managed_projected_tiff'}]) {
    const item = rasterLinks('project-1', layer, {provenance: {...descriptor.provenance, ...p}});
    assert.equal(item.original, null);
    assert.equal(item.layer, plain);
  }
  assert.equal(rasterLinks('project-1', {...layer, kind: 'vector'}, descriptor), null);
  assert.equal(rasterLinks('project-1', {...layer, availability: 'missing'}, descriptor), null);
  assert.equal(rasterLinks('a&x=1', layer, {}).layer, '/api/geospace/download?project_id=a%26x%3D1&layer_id=layer-1');
});

const original = { id: 'p', name: '旧', revision: 1, layers: [{ id: 'l', kind: 'vector' }], view: { mode: '2d', basemap: 'blank', zoom: 2 } };
const newer = { ...original, name: '新', revision: 2, view: { ...original.view, zoom: 6 } };
const conflict = () => Object.assign(new Error('conflict'), {status: 409});

test('a mobile view conflict retries only once with the latest unrelated fields', async () => {
  const changes = [];
  const result = await saveViewChange(original, {mode: '3d'}, async patch => {
    changes.push(patch);
    if (changes.length === 1) throw conflict();
    return {...newer, view: patch.view, revision: 3, layers: [{id:'l'}]};
  }, async () => newer);
  assert.deepEqual(changes, [
    {revision: 1, view: {...original.view, mode:'3d'}},
    {revision: 2, view: {...newer.view, mode:'3d'}},
  ]);
  assert.equal(result.project.name, '新');
  assert.equal(result.project.view.mode, '3d');
  assert.equal(result.project.layers[0].kind, 'vector');
  assert.equal(result.merged, true);
});

test('same-field conflicts never overwrite another user and a second 409 returns the latest snapshot', async () => {
  let calls = 0;
  const fail = async () => { ++calls; throw conflict(); };
  const latest = { ...newer, revision: 3, view: {...newer.view, basemap: 'satellite'} };
  const sameField = await saveViewChange(original, {basemap: 'osm'}, fail, async () => latest);
  assert.equal(calls, 1);
  assert.equal(sameField.conflict, true);
  assert.equal(sameField.project, latest);
  calls = 0;
  const alreadySaved = await saveViewChange(original, {basemap: 'satellite'}, fail, async () => latest);
  assert.equal(calls, 1);
  assert.equal(alreadySaved.project, latest);
  assert.ok(!alreadySaved.conflict);
  calls = 0;
  const raced = await saveViewChange(original, {mode:'3d'}, fail, async () => calls === 1 ? newer : latest);
  assert.equal(calls, 2);
  assert.equal(raced.conflict, true);
  assert.equal(raced.project, latest);
  await assert.rejects(() => saveViewChange(original, {mode:'3d'}, async () => { throw new Error('offline'); }, async () => assert.fail('no retry')), /offline/);
});

test('location receipt verifies known timestamps without fabricating missing ones', () => {
  const now = 1700000000000;
  const fix = (timestamp) => devicePoint({lon: -180, lat: 90, timestamp, accuracy: -1});
  assert.equal(recentDeviceFix(fix(now-60000), now), true);
  assert.equal(recentDeviceFix(fix(now-60001), now), false);
  assert.equal(recentDeviceFix(fix(now+5000), now), true);
  assert.equal(recentDeviceFix(fix(now+5001), now), false);
  assert.equal(recentDeviceFix(fix(undefined), now), false);
  assert.equal(fix(now).accuracy, null);
});

test('explicit overwrite is based on the reviewed conflicting snapshot, not an unknown newer revision', async () => {
  const reviewed = {...newer, revision: 3, view: {...newer.view, basemap:'satellite'}};
  const afterReview = {...reviewed, revision: 4, view:{...reviewed.view, basemap:'blank'}};
  let patches = [];
  const result = await saveViewChange(reviewed, {basemap:'osm'}, async p => {
    patches.push(p); throw conflict();
  }, async () => afterReview);
  assert.equal(result.conflict, true);
  assert.equal(result.project, afterReview);
  assert.deepEqual(patches.map(p=>p.revision), [3]);
  const retry = await saveViewChange(result.project, {basemap:'osm'}, async p => ({
    ...afterReview, view:p.view, revision:5,
  }), async () => assert.fail('not a conflict'));
  assert.equal(retry.project.view.basemap, 'osm');
});
