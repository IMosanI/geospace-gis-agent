import test from 'node:test';
import assert from 'node:assert/strict';
import { getEventListeners } from 'node:events';
import ImageState from 'ol/ImageState.js';
import { get as getProjection } from 'ol/proj.js';
import { prepareRasterImage } from '../src/workbench/prepareRasterImage.mjs';

class ProbeImage extends EventTarget {
  constructor(state = ImageState.IDLE, immediate = false) { super(); this.state = state; this.immediate = immediate; this.loads = 0; this.listeners = new Set(); }
  addEventListener(type, callback, ...options) { if (type === 'change') this.listeners.add(callback); super.addEventListener(type, callback, ...options); }
  removeEventListener(type, callback, ...options) { if (type === 'change') this.listeners.delete(callback); super.removeEventListener(type, callback, ...options); }
  getState() { return this.state; }
  change(state) { this.state = state; this.dispatchEvent(new Event('change')); }
  load() { this.loads++; if (this.state === ImageState.LOADED) return; this.change(this.immediate ? ImageState.LOADED : ImageState.LOADING); }
}
function source(image) {
  const projection = getProjection('EPSG:3857'), calls = [];
  return { projection, calls, getProjection: () => projection, getImage(...args) { calls.push(args); return image; } };
}
const extent = [0, 0, 100, 100];

test('target reprojection parameters reach the source and return its ready image wrapper', async () => {
  const image = new ProbeImage(), input = source(image), abort = new AbortController();
  const projection = getProjection('EPSG:4326'), targetExtent = [-10, -5, 10, 5];
  let resolved = false;
  const pending = prepareRasterImage(input, targetExtent, abort.signal, { projection, resolution: 0.025, pixelRatio: 2 }).then(value => { resolved = true; return value; });
  assert.deepEqual(input.calls, [[targetExtent, 0.025, 2, projection]]);
  await Promise.resolve(); assert.equal(resolved, false);
  image.change(ImageState.LOADED);
  assert.equal(await pending, image);
  assert.equal(image.getState(), ImageState.LOADED);
  assert.equal(image.listeners.size, 0);
  assert.equal(getEventListeners(abort.signal, 'abort').length, 0);
});

test('raster preparation loads the native image wrapper and waits for actual LOADED state', async () => {
  const image = new ProbeImage(), input = source(image), abort = new AbortController(); let ready = false;
  const pending = prepareRasterImage(input, extent, abort.signal).then(() => { ready = true; });
  assert.deepEqual(input.calls, [[extent, 1, 1, input.projection]]);
  assert.equal(image.loads, 1);
  await Promise.resolve(); assert.equal(ready, false);
  image.change(ImageState.LOADED); await pending;
  assert.equal(ready, true);
  assert.equal(image.listeners.size, 0);
  assert.equal(getEventListeners(abort.signal, 'abort').length, 0);
});

test('already-loaded and synchronous load completions cannot miss the readiness event', async () => {
  for (const image of [new ProbeImage(ImageState.LOADED), new ProbeImage(ImageState.IDLE, true)]) {
    await prepareRasterImage(source(image), extent, new AbortController().signal);
    assert.equal(image.listeners.size, 0);
    assert.equal(image.loads, 1);
  }
});

test('failed or empty decoded images reject readiness and release all event handlers', async () => {
  for (const state of [ImageState.ERROR, ImageState.EMPTY]) {
    const image = new ProbeImage(), abort = new AbortController();
    const pending = prepareRasterImage(source(image), extent, abort.signal);
    const failed = assert.rejects(pending, /图像加载失败/);
    image.change(state); await failed;
    assert.equal(image.listeners.size, 0);
    assert.equal(getEventListeners(abort.signal, 'abort').length, 0);
  }
});

test('aborted image preparation cannot become ready after a late decode event', async () => {
  const image = new ProbeImage(), abort = new AbortController();
  const pending = prepareRasterImage(source(image), extent, abort.signal);
  const cancelled = assert.rejects(pending, /关闭|更新/);
  abort.abort(); image.change(ImageState.LOADED); await cancelled;
  assert.equal(image.listeners.size, 0);
  assert.equal(getEventListeners(abort.signal, 'abort').length, 0);
  const preAborted = new AbortController(); preAborted.abort(); const unused = new ProbeImage();
  await assert.rejects(prepareRasterImage(source(unused), extent, preAborted.signal), /关闭|更新/);
  assert.equal(unused.loads, 0);
});

test('timeout and missing image wrappers reject instead of keeping exports pending forever', async () => {
  const image = new ProbeImage(), abort = new AbortController();
  await assert.rejects(prepareRasterImage(source(image), extent, abort.signal, { timeout: 2 }), /超时/);
  assert.equal(image.listeners.size, 0);
  assert.equal(getEventListeners(abort.signal, 'abort').length, 0);
  await assert.rejects(prepareRasterImage(source(null), extent, abort.signal), /范围无效/);
});
