import test from 'node:test';
import assert from 'node:assert/strict';
import { StableMapLayers, mapLayerKey } from '../src/workbench/stableMapLayers.mjs';

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
const tick = async () => { await Promise.resolve(); await Promise.resolve(); };
const clone = value => JSON.parse(JSON.stringify(value));
function layer(id, kind = 'dataset') {
  return { id, name: id, visible: true, resource: { kind, id: 'resource-' + id, version: 'v1' }, style: { opacity: .8, color: '#112233', outline: '#445566', width: 1 } };
}
const vector = { kind: 'vector', geojson: { type: 'FeatureCollection', features: [] } };
const raster = { kind: 'raster', preview_url: '/v1/rasters/source/preview.png?band=1', bounds: [114, 22, 115, 23] };

function fixture(load = async value => value) {
  const calls = [], events = [], attached = new Set(), disposed = [], errors = [];
  const controller = new StableMapLayers({
    create(item, content, signal) {
      const value = { id: item.id, source: Symbol(item.id), serial: calls.length + 1, preview: content.preview_url };
      calls.push({ item, content, signal, value }); return load(value, calls.at(-1));
    },
    update(value, item, order) { value.item = clone(item); value.order = order; },
    attach(value) { attached.add(value); events.push(['attach', value]); },
    detach(value) { attached.delete(value); events.push(['detach', value]); },
    dispose(value) { disposed.push(value); events.push(['dispose', value]); },
    onError(message) { errors.push(message); },
  });
  return { controller, calls, events, attached, disposed, errors };
}

test('view persistence with newly allocated project/content objects preserves loaded vector and raster identities', async t => {
  const f = fixture(); t.after(() => f.controller.close());
  const items = [layer('vector'), layer('raster', 'raster')], contents = { vector, raster };
  await f.controller.sync(items, contents, 'EPSG:3857');
  const identities = [...f.attached];
  for (let iteration = 0; iteration < 5; iteration++) await f.controller.sync(clone(items), clone(contents), 'EPSG:3857');
  assert.equal(f.calls.length, 2);
  assert.deepEqual([...f.attached], identities);
  assert.equal(f.disposed.length, 0);
});

test('opacity, vector style, visibility and ordering update existing layers without fetching the same preview again', async t => {
  const f = fixture(); t.after(() => f.controller.close());
  const front = layer('front'), back = layer('back', 'raster'), contents = { front: vector, back: raster };
  await f.controller.sync([front, back], contents);
  const frontValue = [...f.attached].find(value => value.id === 'front'), backValue = [...f.attached].find(value => value.id === 'back');
  const changed = { ...front, visible: false, style: { ...front.style, color: '#abcdef', width: 4 } };
  await f.controller.sync([{ ...back, style: { ...back.style, opacity: .3 } }, changed], contents);
  assert.equal(f.calls.length, 2);
  assert.equal(frontValue.item.visible, false);
  assert.equal(frontValue.item.style.width, 4);
  assert.equal(backValue.item.style.opacity, .3);
  assert.ok(backValue.order > frontValue.order);
  assert.ok(f.attached.has(frontValue) && f.attached.has(backValue));
  await f.controller.sync([front, back], contents);
  assert.equal(frontValue.item.visible, true);
  assert.equal(f.calls.length, 2);
  assert.equal(f.disposed.length, 0);
});

test('same-key synchronization shares in-flight preview work and commits the latest style instead of the starting snapshot', async t => {
  const ready = deferred(), f = fixture(value => ready.promise.then(() => value)); t.after(() => f.controller.close());
  const initial = layer('raster', 'raster'); let settled = 0;
  const first = f.controller.sync([initial], { raster }).then(() => settled++);
  await tick();
  const second = f.controller.sync([{ ...initial, name: '最新名称', style: { ...initial.style, opacity: .2 } }], { raster: clone(raster) }).then(() => settled++);
  await tick();
  assert.equal(f.calls.length, 1);
  assert.equal(settled, 0);
  assert.equal(f.attached.size, 0);
  ready.resolve(); await Promise.all([first, second]);
  assert.equal(f.attached.size, 1);
  assert.equal([...f.attached][0].item.name, '最新名称');
  assert.equal([...f.attached][0].item.style.opacity, .2);
});

test('draft styles do not fetch old URLs and fast changes can return to the original preview', async t => {
  const ready=deferred(), f=fixture((value,call)=>call.content.preview_raster_style ? ready.promise.then(()=>value) : Promise.resolve(value));
  t.after(()=>f.controller.close());
  const item=layer('raster','raster');
  const changed={...item,style:{...item.style,raster:{mode:'single',band:2}}};
  await f.controller.sync([item],{raster});
  const original=[...f.attached][0];
  await f.controller.sync([changed],{raster});
  assert.equal(f.calls.length,1);
  const applied={...raster,preview_url:'/v1/projects/p/layers/raster/preview.png',preview_raster_style:changed.style.raster};
  const pending=f.controller.sync([changed],{raster:applied});
  await tick();
  assert.equal(f.calls.length,2);
  await f.controller.sync([item],{raster});
  assert.ok(f.calls[1].signal.aborted);
  ready.resolve();
  await pending;
  assert.deepEqual([...f.attached],[original]);
});

test('a changed raster preview leaves the old image attached until replacement is ready, then releases only the old value', async t => {
  const ready = deferred(), f = fixture((value, call) => call.content.preview_url.endsWith('band=2') ? ready.promise.then(() => value) : Promise.resolve(value)); t.after(() => f.controller.close());
  const item = layer('raster', 'raster'); await f.controller.sync([item], { raster });
  const original = [...f.attached][0], updated = { ...raster, preview_url: '/v1/rasters/source/preview.png?band=2' };
  const pending = f.controller.sync([item], { raster: updated }); await tick();
  assert.deepEqual([...f.attached], [original]);
  assert.equal(f.disposed.length, 0);
  ready.resolve(); await pending;
  const replacement = [...f.attached][0];
  assert.notEqual(replacement, original);
  assert.equal(replacement.preview, updated.preview_url);
  assert.deepEqual(f.disposed, [original]);
  assert.ok(f.events.findIndex(([type, value]) => type === 'attach' && value === replacement) < f.events.findIndex(([type, value]) => type === 'detach' && value === original));
});

test('failed replacement preserves the old visible image, reports the error and rejects readiness instead of allowing a partial export', async t => {
  const ready = deferred(); let retry = false;
  const f = fixture((value, call) => call.content.preview_url.endsWith('band=2') && !retry ? ready.promise.then(() => value) : Promise.resolve(value)); t.after(() => f.controller.close());
  const item = layer('raster', 'raster'); await f.controller.sync([item], { raster });
  const original = [...f.attached][0], changed = { ...raster, preview_url: '/v1/rasters/source/preview.png?band=2' };
  const pending = f.controller.sync([item], { raster: changed });
  const failed = assert.rejects(pending, /PNG decode failed/); await tick(); ready.reject(new Error('PNG decode failed')); await failed;
  assert.deepEqual([...f.attached], [original]);
  assert.equal(f.disposed.length, 0);
  assert.equal(f.errors.length, 1);
  assert.match(f.errors[0], /PNG decode failed/);
  retry = true; await f.controller.sync([item], { raster: changed });
  assert.equal(f.calls.length, 3);
  assert.notEqual([...f.attached][0], original);
});

test('reverting to the stable source aborts the obsolete prepare and disposes a late success without attaching it', async t => {
  const ready = deferred(), f = fixture((value, call) => call.content.preview_url.endsWith('band=2') ? ready.promise.then(() => value) : Promise.resolve(value)); t.after(() => f.controller.close());
  const item = layer('raster', 'raster'); await f.controller.sync([item], { raster });
  const original = [...f.attached][0];
  const obsolete = f.controller.sync([item], { raster: { ...raster, preview_url: '/v1/rasters/source/preview.png?band=2' } }); await tick();
  const stale = f.calls[1];
  await f.controller.sync([item], { raster });
  assert.equal(stale.signal.aborted, true);
  assert.deepEqual([...f.attached], [original]);
  ready.resolve(); await obsolete;
  assert.equal(f.calls.length, 2);
  assert.deepEqual([...f.attached], [original]);
  assert.deepEqual(f.disposed, [stale.value]);
  assert.equal(f.errors.length, 0);
});

test('removed or closed layers abort outstanding work and cannot reappear when a loader ignores cancellation', async () => {
  for (const action of ['remove', 'close']) {
    const ready = deferred(), f = fixture(value => ready.promise.then(() => value));
    const pending = f.controller.sync([layer('raster', 'raster')], { raster }); await tick();
    const stale = f.calls[0];
    if (action === 'remove') await f.controller.sync([], {}); else f.controller.close();
    assert.equal(stale.signal.aborted, true);
    ready.resolve(); await pending;
    assert.equal(f.attached.size, 0);
    assert.deepEqual(f.disposed, [stale.value]);
    assert.equal(f.errors.length, 0);
    f.controller.close();
    assert.equal(f.disposed.length, 1);
  }
});

test('hidden sources load only when shown and pending commits respect a later hide and changed order', async t => {
  const ready = deferred(), f = fixture((value, call) => call.item.id === 'raster' ? ready.promise.then(() => value) : Promise.resolve(value)); t.after(() => f.controller.close());
  const item = layer('raster', 'raster'), other = layer('other');
  await f.controller.sync([{ ...item, visible: false }], { raster });
  assert.equal(f.calls.length, 0);
  const pending = f.controller.sync([item, other], { raster, other: vector }); await tick();
  await f.controller.sync([other, { ...item, visible: false }], { raster, other: vector });
  ready.resolve(); await pending;
  const rasterValue = [...f.attached].find(value => value.id === 'raster'), vectorValue = [...f.attached].find(value => value.id === 'other');
  assert.equal(rasterValue.item.visible, false);
  assert.ok(vectorValue.order > rasterValue.order);
  await f.controller.sync([other, item], { raster, other: vector });
  assert.equal(rasterValue.item.visible, true);
  assert.equal(f.calls.length, 2);
});

test('resource version, preview bounds and projection changes invalidate content while unrelated style stays outside the key', () => {
  const item = layer('raster', 'raster'), key = mapLayerKey(item, raster, 'EPSG:3857');
  assert.equal(mapLayerKey({ ...item, name: 'renamed', style: { ...item.style, opacity: .1 } }, clone(raster), 'EPSG:3857'), key);
  assert.notEqual(mapLayerKey({ ...item, resource: { ...item.resource, version: 'v2' } }, raster, 'EPSG:3857'), key);
  assert.notEqual(mapLayerKey(item, { ...raster, bounds: [114, 22, 116, 24] }, 'EPSG:3857'), key);
  assert.notEqual(mapLayerKey(item, raster, 'EPSG:32650'), key);
});
