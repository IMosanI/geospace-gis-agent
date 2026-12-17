import test from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { compileComponent, domHarness, React, act } from './helpers/react-dom.mjs';
import { GLOBE_PROJECTION_TYPE } from '../src/workbench/globeLayers.mjs';

let instances = [];
let observers = [];

class MockMap extends EventEmitter {
  constructor(options) {
    super();
    this.options = options;
    this.sources = new Map();
    this.layers = new Map();
    for (const layer of options.style?.layers || []) {
      this.layers.set(layer.id, {
        ...layer,
        layout: { ...(layer.layout || {}) },
        paint: { ...(layer.paint || {}) },
      });
    }
    this.canvas = document.createElement('canvas');
    this._center = { lng: options.center?.[0] ?? 104.5, lat: options.center?.[1] ?? 34.5 };
    this._zoom = options.zoom ?? 2.2;
    this._bearing = options.bearing ?? 0;
    this._pitch = options.pitch ?? 0;
    this.styleLoaded = false;
    this.projections = [];
    this.skies = [];
    this.eased = [];
    this.flown = [];
    this.fitted = [];
    this.touchPitch = { enable: () => (this.touchPitchEnabled = true), disable: () => (this.touchPitchEnabled = false) };
    this.dragRotate = { enable: () => (this.dragRotateEnabled = true), disable: () => (this.dragRotateEnabled = false) };
    instances.push(this);
  }
  once(event, fn) {
    if (event === 'style.load') {
      return super.once(event, (...args) => {
        this.styleLoaded = true;
        fn(...args);
      });
    }
    return super.once(event, fn);
  }
  isStyleLoaded() {
    return this.styleLoaded;
  }
  addSource(id, source) {
    this.sources.set(id, {
      ...source,
      setData(data) {
        this.data = data;
      },
      setTiles(tiles) {
        this.tiles = tiles;
      },
    });
  }
  getSource(id) {
    return this.sources.get(id);
  }
  removeSource(id) {
    this.sources.delete(id);
  }
  addLayer(layer) {
    layer.layout = layer.layout || {};
    layer.paint = layer.paint || {};
    this.layers.set(layer.id, layer);
  }
  getLayer(id) {
    return this.layers.get(id);
  }
  removeLayer(id) {
    this.layers.delete(id);
  }
  moveLayer() {}
  setLayoutProperty(id, key, value) {
    this.layers.get(id).layout[key] = value;
  }
  setPaintProperty(id, key, value) {
    this.layers.get(id).paint[key] = value;
  }
  setFilter(id, filter) {
    this.layers.get(id).filter = filter;
  }
  setProjection(proj) {
    if (!this.styleLoaded) throw new Error('Style is not done loading.');
    this.projections.push(proj);
  }
  setSky(sky) {
    if (!this.styleLoaded) throw new Error('Style is not done loading.');
    this.skies.push(sky);
  }
  easeTo(opts) {
    this.eased.push(opts);
    if (opts?.pitch != null) this._pitch = opts.pitch;
    if (opts?.bearing != null) this._bearing = opts.bearing;
  }
  flyTo(opts) {
    this.flown.push(opts);
    if (opts?.center) this._center = { lng: opts.center[0], lat: opts.center[1] };
    if (opts?.zoom != null) this._zoom = opts.zoom;
    if (opts?.pitch != null) this._pitch = opts.pitch;
  }
  fitBounds(bounds, opts) {
    this.fitted.push({ bounds, opts });
  }
  getCenter() {
    return this._center;
  }
  getZoom() {
    return this._zoom;
  }
  getBearing() {
    return this._bearing;
  }
  getPitch() {
    return this._pitch;
  }
  getCanvas() {
    return this.canvas;
  }
  getContainer() {
    return this.options.container;
  }
  resize(eventData) {
    this.resized = true;
    this.emit('moveend', eventData);
  }
  redraw() {
    this.redrawn = (this.redrawn || 0) + 1;
  }
  remove() {
    this.removed = true;
    this.removeAllListeners();
  }
}

const plugin = {
  name: 'mock-mobile-globe-sdk',
  setup(build) {
    build.onResolve({ filter: /^(maplibre-gl|geospace-globe-worker)$/ }, args => ({
      path: args.path,
      namespace: 'test-mobile-globe',
    }));
    build.onLoad({ filter: /.*/, namespace: 'test-mobile-globe' }, args => ({
      contents:
        args.path === 'geospace-globe-worker'
          ? 'export default ' + JSON.stringify('worker')
          : 'export const Map=globalThis.__mobileGlobeSDK.Map, addProtocol=()=>{}, removeProtocol=()=>{}, setWorkerUrl=()=>{};',
      loader: 'js',
    }));
  },
};

globalThis.__mobileGlobeSDK = { Map: MockMap };
const MobileMapPane = await compileComponent(
  new URL('../src/workbench/MobileMapPane.tsx', import.meta.url),
  'MobileMapPane',
  [plugin]
);
delete globalThis.__mobileGlobeSDK;

async function setup(t) {
  const view = await domHarness();
  instances = [];
  observers = [];
  const prevRO = globalThis.ResizeObserver;
  globalThis.ResizeObserver = class {
    constructor(fn) {
      this.fn = fn;
      observers.push(this);
    }
    observe() {}
    disconnect() {
      this.disconnected = true;
    }
  };
  t.after(async () => {
    await view.cleanup();
    if (prevRO === undefined) delete globalThis.ResizeObserver;
    else globalThis.ResizeObserver = prevRO;
  });
  return view;
}

const sampleLayer = {
  id: 'layer-1',
  name: '样本点',
  visible: true,
  resource: { kind: 'dataset', id: 'ds-1', version: 'v1' },
  style: { color: '#38bdf8', outline: '#ffffff', width: 2, opacity: 0.9 },
};
const sampleGeoJson = {
  type: 'FeatureCollection',
  features: [{ type: 'Feature', properties: { name: 'A' }, geometry: { type: 'Point', coordinates: [116.3, 29.1] } }],
};
const baseProject = {
  id: 'proj-1',
  name: 'Mobile Test',
  revision: 1,
  layers: [sampleLayer],
  view: { center: [116.3, 29.1], zoom: 10, basemap: 'blank', crs: 'EPSG:4326', mode: '3d', bearing: 0, pitch: 22 },
};

test('MobileMapPane renders 3D Globe with offline country borders, toggles 2D/satellite, and handles GPS/tap', async t => {
  const v = await setup(t);
  const modeCalls = [];
  const basemapCalls = [];
  const picked = [];

  const renderPane = extra =>
    v.render(
      React.createElement(MobileMapPane, {
        project: baseProject,
        contents: { 'layer-1': { kind: 'vector', geojson: sampleGeoJson, descriptor: { bbox: [116.2, 29.0, 116.4, 29.2] } } },
        basemap: 'blank',
        mode: '3d',
        gps: { lon: 116.31, lat: 29.11, accuracy: 25 },
        flyToToken: 0,
        onChangeMode: m => modeCalls.push(m),
        onChangeBasemap: b => basemapCalls.push(b),
        onPickCoordinate: (lon, lat) => picked.push([lon, lat]),
        ...extra,
      })
    );

  await renderPane({});
  const map1 = instances[0];
  assert.deepEqual(map1.options.style.projection.type, GLOBE_PROJECTION_TYPE);
  assert.ok(map1.options.style.sources['world-borders']);
  assert.equal(map1.options.style.sources['world-borders'].type, 'geojson');

  await act(async () => {
    map1.emit('style.load');
    await Promise.resolve();
  });

  assert.ok(map1.getSource('gs-mobile-gps'));
  assert.ok(map1.getLayer('gs-mobile-gps-halo'));
  assert.ok(map1.getLayer('gs-mobile-gps-dot'));
  assert.equal(map1.fitted.length, 1);

  // Tap coordinate picks canonical WGS84 coordinates
  map1.emit('click', { lngLat: { lng: 200.1234567, lat: 31.654321 } });
  assert.deepEqual(picked, [[-159.876543, 31.654321]]);

  // Switch to 2D via floating control and verify in-place projection + sky switch
  const btn2d = v.container.querySelector('button[aria-pressed="false"]');
  assert.match(btn2d.textContent, /2D 平面/);
  btn2d.click();
  assert.deepEqual(modeCalls, ['2d']);

  await renderPane({ mode: '2d' });
  assert.equal(instances.length, 1);
  assert.deepEqual(map1.projections.at(-1), { type: 'mercator' });
  assert.equal(map1.skies.at(-1), undefined);
  assert.equal(map1.touchPitchEnabled, false);
  assert.deepEqual(map1.eased.at(-1), { pitch: 0, bearing: 0, duration: 350 });

  // Pan/move camera and switch basemap to satellite, preserving camera state
  map1._center = { lng: 118.5, lat: 32.0 };
  map1._zoom = 7.5;
  map1.emit('moveend');

  const satBtn = [...v.container.querySelectorAll('button')].find(b => b.textContent.includes('卫星影像'));
  satBtn.click();
  assert.deepEqual(basemapCalls, ['satellite']);

  await renderPane({ mode: '2d', basemap: 'satellite' });
  assert.equal(instances.length, 2);
  const map2 = instances[1];
  assert.ok(map2.options.style.sources.satellite);
  assert.match(map2.options.style.sources.satellite.tiles[0], /World_Imagery/);
  assert.deepEqual(map2.options.center, [118.5, 32.0]);
  assert.equal(map2.options.zoom, 7.5);

  await act(async () => {
    map2.emit('style.load');
    await Promise.resolve();
  });

  // Trigger flyToToken -> flies to GPS location
  await renderPane({ mode: '3d', basemap: 'satellite', flyToToken: 1 });
  assert.deepEqual(map2.projections.at(-1), { type: GLOBE_PROJECTION_TYPE });
  assert.ok(map2.flown.length >= 1);
  assert.deepEqual(map2.flown.at(-1).center, [116.31, 29.11]);
});

test('MobileMapPane updates sky and blank border paint colors in-place when switching theme', async t => {
  const v = await setup(t);
  await v.render(
    React.createElement(MobileMapPane, {
      project: baseProject,
      contents: { 'layer-1': { kind: 'vector', geojson: sampleGeoJson, descriptor: { bbox: [116.2, 29.0, 116.4, 29.2] } } },
      basemap: 'blank',
      mode: '3d',
      theme: 'dark',
      gps: { lon: 116.31, lat: 29.11, accuracy: 25 },
      flyToToken: 0,
      onChangeMode: () => {},
      onChangeBasemap: () => {},
      onPickCoordinate: () => {},
    })
  );
  assert.equal(instances.length, 1);
  const map = instances[0];
  await act(async () => {
    map.emit('style.load');
    await Promise.resolve();
  });

  await v.render(
    React.createElement(MobileMapPane, {
      project: baseProject,
      contents: { 'layer-1': { kind: 'vector', geojson: sampleGeoJson, descriptor: { bbox: [116.2, 29.0, 116.4, 29.2] } } },
      basemap: 'blank',
      mode: '3d',
      theme: 'light',
      gps: { lon: 116.31, lat: 29.11, accuracy: 25 },
      flyToToken: 0,
      onChangeMode: () => {},
      onChangeBasemap: () => {},
      onPickCoordinate: () => {},
    })
  );
  assert.equal(instances.length, 1);
  assert.equal(map.skies.at(-1)['sky-color'], '#edf3fa');
  assert.equal(map.getLayer('ground').paint['background-color'], '#f8fafc');
  assert.equal(map.getLayer('world-coastline').paint['line-color'], '#94a3b8');
  assert.equal(map.getLayer('world-borders').paint['line-color'], '#475569');
});
