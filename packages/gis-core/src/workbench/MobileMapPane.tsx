import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Map as GlobeMap } from 'maplibre-gl';
import type { Content, Layer, Project } from './api';
import { api } from './api';
import { MapSyncGate } from './mapState.mjs';
import { StableMapLayers, mapLayerKey } from './stableMapLayers.mjs';
import { acquireGlobeWorker } from './globeWorker.mjs';
import {
  GLOBE_PROJECTION_TYPE,
  blankGlobeColors,
  canonicalLongitude,
  globeSky,
  globeStyle,
  rasterCorners,
  vectorSpecs,
} from './globeLayers.mjs';
import { graduatedModel } from './vectorClassification.mjs';
import { vectorAttribution,wmsAttribution, wmsTileTemplate } from './wmsTiles.mjs';

export type MobileBasemap = 'blank' | 'satellite' | 'osm';
export type MobileMapMode = '3d' | '2d';

export interface MobileMapPaneProps {
  project: Project | null;
  contents: Record<string, Content>;
  basemap: MobileBasemap;
  mode: MobileMapMode;
  theme?: 'dark' | 'light';
  gps: { lon: number | null; lat: number | null; accuracy?: number | null };
  flyToToken?: number;
  onChangeBasemap: (basemap: MobileBasemap) => void;
  onChangeMode: (mode: MobileMapMode) => void;
  onPickCoordinate: (lon: number, lat: number) => void;
  onError?: (message: string) => void;
}

const DEFAULT_CAMERA = {
  center: [104.5, 34.5] as [number, number],
  zoom: 2.2,
  bearing: 0,
  pitch: 22,
};

function gpsFeatureCollection(gps: MobileMapPaneProps['gps']) {
  const lon = Number(gps.lon);
  const lat = Number(gps.lat);
  if (
    gps.lon == null ||
    gps.lat == null ||
    !Number.isFinite(lon) ||
    !Number.isFinite(lat) ||
    lon < -180 ||
    lon > 180 ||
    lat < -90 ||
    lat > 90
  ) {
    return { type: 'FeatureCollection', features: [] as any[] };
  }
  return {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [lon, lat] },
        properties: { accuracy: gps.accuracy ?? null },
      },
    ],
  };
}

function extendBoundsFromCoords(coords: any, bounds: [number, number, number, number]) {
  if (!Array.isArray(coords)) return;
  if (coords.length >= 2 && typeof coords[0] === 'number' && typeof coords[1] === 'number') {
    const lon = coords[0];
    const lat = coords[1];
    if (Number.isFinite(lon) && Number.isFinite(lat)) {
      bounds[0] = Math.min(bounds[0], lon);
      bounds[1] = Math.min(bounds[1], lat);
      bounds[2] = Math.max(bounds[2], lon);
      bounds[3] = Math.max(bounds[3], lat);
    }
    return;
  }
  for (const child of coords) extendBoundsFromCoords(child, bounds);
}

function collectVisibleBounds(
  project: Project | null,
  contents: Record<string, Content>
): [number, number, number, number] | null {
  if (!project?.layers?.length) return null;
  const bounds: [number, number, number, number] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const layer of project.layers) {
    if (!layer.visible) continue;
    const content = contents[layer.id];
    if (!content) continue;
    const rawBox = content.descriptor?.bbox || content.bounds;
    if (Array.isArray(rawBox) && rawBox.length === 4 && rawBox.every(Number.isFinite)) {
      bounds[0] = Math.min(bounds[0], rawBox[0]);
      bounds[1] = Math.min(bounds[1], rawBox[1]);
      bounds[2] = Math.max(bounds[2], rawBox[2]);
      bounds[3] = Math.max(bounds[3], rawBox[3]);
      continue;
    }
    if (content.kind === 'vector' && Array.isArray(content.geojson?.features)) {
      for (const feat of content.geojson.features) {
        if (feat?.geometry?.type === 'GeometryCollection') {
          for (const g of feat.geometry.geometries || []) extendBoundsFromCoords(g?.coordinates, bounds);
        } else {
          extendBoundsFromCoords(feat?.geometry?.coordinates, bounds);
        }
      }
    }
  }
  if (!bounds.every(Number.isFinite)) return null;
  const padLon = bounds[2] - bounds[0] < 1e-4 ? 0.005 : 0;
  const padLat = bounds[3] - bounds[1] < 1e-4 ? 0.005 : 0;
  return [
    Math.max(-180, bounds[0] - padLon),
    Math.max(-85, bounds[1] - padLat),
    Math.min(180, bounds[2] + padLon),
    Math.min(85, bounds[3] + padLat),
  ];
}

export function MobileMapPane(props: MobileMapPaneProps) {
  const element = useRef<HTMLDivElement>(null);
  const map = useRef<GlobeMap | null>(null);
  const current = useRef(props);
  current.current = props;

  const stable = useRef<any>(null);
  const scope = useRef<any>(null);
  const counter = useRef(0);
  const cameraRef = useRef({ ...DEFAULT_CAMERA, pitch: props.mode === '3d' ? DEFAULT_CAMERA.pitch : 0 });
  const userInteractedRef = useRef(false);
  const programmaticMoveRef = useRef(false);
  const fittedProjectRef = useRef<string | null>(null);
  const prevFlyTokenRef = useRef<number>(props.flyToToken || 0);

  const [ready, setReady] = useState(false);
  const [webglError, setWebglError] = useState('');
  const [hudView, setHudView] = useState({
    lon: DEFAULT_CAMERA.center[0],
    lat: DEFAULT_CAMERA.center[1],
    zoom: DEFAULT_CAMERA.zoom,
    pitch: props.mode === '3d' ? DEFAULT_CAMERA.pitch : 0,
  });

  function withProgrammaticMove(fn: () => void) {
    programmaticMoveRef.current = true;
    try {
      fn();
    } finally {
      setTimeout(() => {
        programmaticMoveRef.current = false;
      }, 60);
    }
  }

  function fitVisibleOrGlobe(forceGlobeReset = false) {
    const instance = map.current;
    if (!instance) return;
    const p = current.current;
    const box = forceGlobeReset ? null : collectVisibleBounds(p.project, p.contents);
    if (box) {
      withProgrammaticMove(() => {
        instance.fitBounds(
          [
            [box[0], box[1]],
            [box[2], box[3]],
          ],
          { padding: 42, maxZoom: 15, duration: 500 }
        );
      });
      return;
    }
    withProgrammaticMove(() => {
      instance.flyTo?.({
        center: DEFAULT_CAMERA.center,
        zoom: 2.1,
        bearing: 0,
        pitch: p.mode === '3d' ? 22 : 0,
        duration: 700,
      });
    });
  }

  function flyToGpsLocation() {
    const instance = map.current;
    const p = current.current;
    const lon = Number(p.gps.lon);
    const lat = Number(p.gps.lat);
    if (!instance || p.gps.lon == null || p.gps.lat == null || !Number.isFinite(lon) || !Number.isFinite(lat)) return;
    userInteractedRef.current = true;
    const currentZoom = typeof instance.getZoom === 'function' ? instance.getZoom() : 2.2;
    withProgrammaticMove(() => {
      instance.flyTo?.({
        center: [lon, lat],
        zoom: Math.max(currentZoom, 14),
        pitch: p.mode === '3d' ? 48 : 0,
        duration: 850,
      });
    });
  }

  async function createLayer(item: Layer, content: Content, signal: AbortSignal) {
    const view = current.current.project?.view;
    const id = 'gs-mobile-layer-' + ++counter.current;
    const specs =
      content.kind === 'vector'
        ? vectorSpecs(id, item.style, null, view)
        : [
            {
              id: id + '-image',
              type: 'raster',
              source: id,
              paint: { 'raster-opacity': item.style.opacity, 'raster-fade-duration': 0 },
            },
          ];

    if (content.kind === 'vector') {
      return {
        id,
        specs,
        source: { type: 'geojson', data: content.geojson, generateId: true, attribution: vectorAttribution(content.descriptor) },
        geojson: content.geojson,
        item,
        order: 0,
      };
    }

    if (content.kind === 'wms') {
      const pid = current.current.project?.id || '';
      const url = wmsTileTemplate(
        pid,
        item.id,
        item.resource.version,
        item.style.wms?.style || '',
        content.connection_revision || 1
      );
      return {
        id,
        specs,
        source: {
          type: 'raster',
          tiles: [url],
          tileSize: 256,
          maxzoom: 22,
          attribution: wmsAttribution(content.descriptor),
        },
        tileUrl: url,
        connectionRevision: content.connection_revision || 1,
        item,
        order: 0,
      };
    }

    if (!content.preview_url || !content.bounds) throw new Error('栅格缺少预览地址或范围');
    let url: string | undefined;
    try {
      const result = await api('GET', content.preview_url, undefined, signal);
      if (signal.aborted) throw new Error('预览已取消');
      const bytes = Uint8Array.from(atob(result.data), (c: string) => c.charCodeAt(0));
      url = URL.createObjectURL(new Blob([bytes], { type: result.media_type }));
      const image = new Image();
      image.src = url;
      await image.decode();
      if (signal.aborted) throw new Error('预览已取消');
      return {
        id,
        specs,
        source: { type: 'image', url, coordinates: rasterCorners(content.bounds) },
        url,
        item,
        order: 0,
        legendKey: mapLayerKey(item, content, 'mobile-WGS84'),
      };
    } catch (error) {
      if (url) URL.revokeObjectURL(url);
      throw error;
    }
  }

  function updateLayer(value: any, item: Layer, order: number) {
    value.item = item;
    value.order = order;
    const instance = map.current;
    if (!instance) return;
    const view = current.current.project?.view;
    if (value.source.type === 'geojson') {
      const key = JSON.stringify(item.style.classification || null);
      if (value.classificationKey !== key) {
        value.classificationKey = key;
        value.classification = graduatedModel(value.source.data, item.style.classification);
      }
    }
    if (value.source.type === 'raster' && value.tileUrl && current.current.project?.id) {
      const url = wmsTileTemplate(
        current.current.project.id,
        item.id,
        item.resource.version,
        item.style.wms?.style || '',
        value.connectionRevision
      );
      if (url !== value.tileUrl) {
        value.tileUrl = url;
        value.source.tiles = [url];
        (instance.getSource(value.id) as any)?.setTiles?.([url]);
      }
    }
    const specs =
      value.source.type === 'geojson'
        ? vectorSpecs(value.id, item.style, value.classification, view)
        : [{ id: value.id + '-image', paint: { 'raster-opacity': item.style.opacity, 'raster-fade-duration': 0 } }];
    value.specs = specs.map((spec: any, index: number) => ({
      ...value.specs[index],
      layout: spec.layout,
      filter: spec.filter,
      paint: spec.paint,
    }));
    for (const spec of value.specs) {
      if (instance.getLayer(spec.id)) {
        const visible = item.visible && spec.layout?.visibility !== 'none';
        instance.setLayoutProperty(spec.id, 'visibility', visible ? 'visible' : 'none');
        if (spec.filter && typeof (instance as any).setFilter === 'function') {
          (instance as any).setFilter(spec.id, spec.filter);
        }
        for (const [key, val] of Object.entries(spec.paint || {})) {
          instance.setPaintProperty(spec.id, key, val);
        }
      }
    }
  }

  function reorderLayers() {
    const instance = map.current;
    if (!instance || !stable.current) return;
    const values = Array.from(stable.current.records.values() as Iterable<any>)
      .map(record => record.value)
      .sort((a, b) => a.order - b.order);
    const beforeId = instance.getLayer('gs-mobile-gps-halo') ? 'gs-mobile-gps-halo' : undefined;
    for (const value of values) {
      for (const spec of value.specs) {
        if (instance.getLayer(spec.id)) instance.moveLayer(spec.id, beforeId);
      }
    }
  }

  function requestLayerSync() {
    const owned = map.current;
    if (!owned || !scope.current?.ready || !stable.current) return;
    const p = current.current;
    const layers = p.project?.layers || [];
    scope.current.gate.run(
      stable.current.sync(layers, p.contents, 'mobile-WGS84').then(() => {
        if (map.current !== owned) return;
        reorderLayers();
        const pid = p.project?.id || null;
        if (pid && fittedProjectRef.current !== pid && !userInteractedRef.current) {
          const box = collectVisibleBounds(p.project, p.contents);
          if (box) {
            fittedProjectRef.current = pid;
            fitVisibleOrGlobe(false);
          }
        }
      })
    );
  }

  useEffect(() => {
    if (!element.current) return;
    setReady(false);
    setWebglError('');
    const abort = new AbortController();
    const gate = new MapSyncGate();
    const releaseWorker = acquireGlobeWorker();
    scope.current = { signal: abort.signal, gate, ready: false };

    let instance: GlobeMap | undefined;
    let resize: ResizeObserver | undefined;
    const initialMode = current.current.mode;
    const cam = cameraRef.current;

    try {
      instance = new GlobeMap({
        container: element.current,
        style: globeStyle(props.basemap, {
          projection: initialMode === '3d' ? 'globe' : 'mercator',
          theme: current.current.theme || 'dark',
        }) as any,
        center: cam.center,
        zoom: cam.zoom,
        bearing: cam.bearing,
        pitch: initialMode === '3d' ? cam.pitch : 0,
        minZoom: 0,
        maxZoom: 20,
        maxPitch: 75,
        canvasContextAttributes: { antialias: true },
        attributionControl: { compact: true },
      });
      map.current = instance;
      const owned = instance;

      if (initialMode === '2d') {
        (owned as any).touchPitch?.disable?.();
      }

      stable.current = new StableMapLayers({
        create: createLayer,
        update: updateLayer,
        attach: (value: any) => {
          owned.addSource(value.id, value.source);
          const beforeId = owned.getLayer('gs-mobile-gps-halo') ? 'gs-mobile-gps-halo' : undefined;
          for (const spec of value.specs) {
            const vis = value.item.visible && spec.layout?.visibility !== 'none' ? 'visible' : 'none';
            owned.addLayer({ ...spec, layout: { ...(spec.layout || {}), visibility: vis } }, beforeId);
          }
        },
        detach: (value: any) => {
          for (const spec of value.specs) {
            if (owned.getLayer(spec.id)) owned.removeLayer(spec.id);
          }
        },
        dispose: (value: any) => {
          if (owned.getSource(value.id)) owned.removeSource(value.id);
          if (value.url) URL.revokeObjectURL(value.url);
        },
        onError: (message: string) => {
          if (map.current === owned && !abort.signal.aborted) {
            current.current.onError?.(message);
          }
        },
      });

      instance.once('style.load', () => {
        if (abort.signal.aborted || map.current !== owned) return;
        owned.addSource('gs-mobile-gps', {
          type: 'geojson',
          data: gpsFeatureCollection(current.current.gps) as any,
        });
        owned.addLayer({
          id: 'gs-mobile-gps-halo',
          type: 'circle',
          source: 'gs-mobile-gps',
          paint: {
            'circle-radius': 13,
            'circle-color': '#38bdf8',
            'circle-opacity': 0.28,
            'circle-stroke-color': '#8fd0ff',
            'circle-stroke-width': 1.5,
          },
        } as any);
        owned.addLayer({
          id: 'gs-mobile-gps-dot',
          type: 'circle',
          source: 'gs-mobile-gps',
          paint: {
            'circle-radius': 6,
            'circle-color': '#3b82f6',
            'circle-stroke-color': '#ffffff',
            'circle-stroke-width': 2,
          },
        } as any);
        scope.current.ready = true;
        setReady(true);
        requestLayerSync();
        gate.markReady();
      });

      instance.on('moveend', (event: any) => {
        if (abort.signal.aborted || event?._gsResize) return;
        if (!programmaticMoveRef.current) userInteractedRef.current = true;
        const center = owned.getCenter();
        const zoom = owned.getZoom();
        const bearing = canonicalLongitude(owned.getBearing());
        const pitch = owned.getPitch();
        const nextCam = {
          center: [canonicalLongitude(center.lng), center.lat] as [number, number],
          zoom,
          bearing,
          pitch,
        };
        cameraRef.current = nextCam;
        setHudView({
          lon: nextCam.center[0],
          lat: nextCam.center[1],
          zoom,
          pitch,
        });
      });

      instance.on('click', (event: any) => {
        if (abort.signal.aborted) return;
        const lon = Number(canonicalLongitude(event.lngLat.lng).toFixed(6));
        const lat = Number(event.lngLat.lat.toFixed(6));
        current.current.onPickCoordinate(lon, lat);
      });

      let tileErrorReported = false;
      instance.on('error', (event: any) => {
        if (abort.signal.aborted || tileErrorReported) return;
        tileErrorReported = true;
        const detail = event?.error?.message || '';
        current.current.onError?.(
          detail.includes('/api/geospace/wms?')
            ? 'WMS 在线图层加载失败，请检查服务连接'
            : '底图瓦片加载受限，可切换「离线国界」模式'
        );
      });

      let lastWidth = element.current.clientWidth;
      let lastHeight = element.current.clientHeight;
      resize = new ResizeObserver(() => {
        const el = element.current;
        if (!el || abort.signal.aborted) return;
        const width = el.clientWidth;
        const height = el.clientHeight;
        if (width <= 0 || height <= 0 || (width === lastWidth && height === lastHeight)) return;
        lastWidth = width;
        lastHeight = height;
        owned.resize({ _gsResize: true } as any);
        if (scope.current?.ready && typeof (owned as any).redraw === 'function') {
          (owned as any).redraw();
        }
      });
      resize.observe(element.current);
    } catch (error: any) {
      gate.run(Promise.reject(error)).catch(() => {});
      gate.markReady();
      const message = '三维地球初始化失败：' + (error?.message || '当前设备 WebGL 不可用');
      setWebglError(message);
      current.current.onError?.(message);
    }

    return () => {
      abort.abort();
      gate.close();
      scope.current = null;
      stable.current?.close();
      stable.current = null;
      resize?.disconnect();
      instance?.remove();
      map.current = null;
      releaseWorker();
    };
  }, [props.basemap]);

  useEffect(() => {
    const instance = map.current;
    if (!instance || !ready || !scope.current?.ready) return;
    if (typeof (instance as any).isStyleLoaded === 'function' && !(instance as any).isStyleLoaded()) return;
    const is3d = props.mode === '3d';
    (instance as any).setProjection?.({ type: is3d ? GLOBE_PROJECTION_TYPE : 'mercator' });
    (instance as any).setSky?.(is3d ? globeSky(props.basemap, current.current.theme || 'dark') : undefined);

    if (is3d) {
      (instance as any).touchPitch?.enable?.();
      (instance as any).dragRotate?.enable?.();
      const curPitch = typeof instance.getPitch === 'function' ? instance.getPitch() : 0;
      const curZoom = typeof instance.getZoom === 'function' ? instance.getZoom() : cameraRef.current.zoom;
      if (curPitch < 15) {
        const nextPitch = curZoom > 5 ? 45 : 22;
        cameraRef.current.pitch = nextPitch;
        setHudView(v => ({ ...v, pitch: nextPitch }));
        withProgrammaticMove(() => {
          (instance as any).easeTo?.({ pitch: nextPitch, duration: 400 });
        });
      }
    } else {
      (instance as any).touchPitch?.disable?.();
      cameraRef.current.pitch = 0;
      cameraRef.current.bearing = 0;
      setHudView(v => ({ ...v, pitch: 0 }));
      withProgrammaticMove(() => {
        (instance as any).easeTo?.({ pitch: 0, bearing: 0, duration: 350 });
      });
    }
  }, [props.mode, ready]);

  useEffect(() => {
    const instance = map.current;
    if (!instance || !ready || !scope.current?.ready) return;
    if (typeof (instance as any).isStyleLoaded === 'function' && !(instance as any).isStyleLoaded()) return;
    const effectiveTheme = props.theme || 'dark';
    const is3d = props.mode === '3d';
    (instance as any).setSky?.(is3d ? globeSky(props.basemap, effectiveTheme) : undefined);
    if (props.basemap === 'blank') {
      const colors = blankGlobeColors(effectiveTheme);
      if (instance.getLayer('ground')) instance.setPaintProperty('ground', 'background-color', colors.ground);
      if (instance.getLayer('world-coastline')) instance.setPaintProperty('world-coastline', 'line-color', colors.coastline);
      if (instance.getLayer('world-borders')) instance.setPaintProperty('world-borders', 'line-color', colors.border);
    }
  }, [props.theme, props.basemap, props.mode, ready]);

  useEffect(() => {
    requestLayerSync();
  }, [props.project?.id, props.project?.layers, props.contents, ready]);

  useEffect(() => {
    const instance = map.current;
    if (!instance || !ready || !scope.current?.ready) return;
    const source = instance.getSource('gs-mobile-gps') as any;
    source?.setData?.(gpsFeatureCollection(props.gps));
  }, [props.gps.lon, props.gps.lat, props.gps.accuracy, ready]);

  useEffect(() => {
    if (!props.flyToToken || props.flyToToken === prevFlyTokenRef.current) return;
    prevFlyTokenRef.current = props.flyToToken;
    if (ready && scope.current?.ready) flyToGpsLocation();
  }, [props.flyToToken, ready]);

  const hasValidGps = useMemo(() => {
    const lon = Number(props.gps.lon);
    const lat = Number(props.gps.lat);
    return (
      props.gps.lon != null &&
      props.gps.lat != null &&
      Number.isFinite(lon) &&
      Number.isFinite(lat) &&
      lon >= -180 &&
      lon <= 180 &&
      lat >= -90 &&
      lat <= 90
    );
  }, [props.gps.lon, props.gps.lat]);

  return (
    <div className="mobile-map-stage">
      <div
        ref={element}
        className="mobile-map-canvas"
        aria-label={props.mode === '3d' ? '移动端三维地球地图' : '移动端二维平面地图'}
      />

      {webglError && (
        <div className="mobile-map-fallback" role="alert">
          <strong>无法渲染交互地球视图</strong>
          <p>{webglError}</p>
        </div>
      )}

      <div className="mobile-map-hud-top">
        <div className="mobile-map-pill" role="group" aria-label="切换三维或二维视图">
          <button
            type="button"
            className={props.mode === '3d' ? 'is-active' : ''}
            aria-pressed={props.mode === '3d'}
            onClick={() => props.onChangeMode('3d')}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2Zm6.93 9h-3.17a15.6 15.6 0 0 0-1.18-5.01A8.03 8.03 0 0 1 18.93 11ZM12 4.04c.83 1.2 1.48 2.95 1.82 4.96h-3.64c.34-2.01.99-3.76 1.82-4.96ZM9.42 5.99A15.6 15.6 0 0 0 8.24 11H5.07a8.03 8.03 0 0 1 4.35-5.01ZM5.07 13h3.17a15.6 15.6 0 0 0 1.18 5.01A8.03 8.03 0 0 1 5.07 13ZM12 19.96c-.83-1.2-1.48-2.95-1.82-4.96h3.64c-.34 2.01-.99 3.76-1.82 4.96ZM14.58 18.01A15.6 15.6 0 0 0 15.76 13h3.17a8.03 8.03 0 0 1-4.35 5.01Z" />
            </svg>
            <span>3D 地球</span>
          </button>
          <button
            type="button"
            className={props.mode === '2d' ? 'is-active' : ''}
            aria-pressed={props.mode === '2d'}
            onClick={() => props.onChangeMode('2d')}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M15 5 9 3 3.36 4.9A.5.5 0 0 0 3 5.38v15.12a.5.5 0 0 0 .66.47L9 19l6 2 5.64-1.9a.5.5 0 0 0 .36-.48V3.5a.5.5 0 0 0-.66-.47ZM15 19l-6-2V5l6 2Z" />
            </svg>
            <span>2D 平面</span>
          </button>
        </div>

        <div className="mobile-map-pill" role="group" aria-label="切换地图底图">
          <button
            type="button"
            className={props.basemap === 'blank' ? 'is-active' : ''}
            aria-pressed={props.basemap === 'blank'}
            onClick={() => props.onChangeBasemap('blank')}
          >
            <span>离线国界</span>
          </button>
          <button
            type="button"
            className={props.basemap === 'satellite' ? 'is-active' : ''}
            aria-pressed={props.basemap === 'satellite'}
            onClick={() => props.onChangeBasemap('satellite')}
          >
            <span>卫星影像</span>
          </button>
          <button
            type="button"
            className={props.basemap === 'osm' ? 'is-active' : ''}
            aria-pressed={props.basemap === 'osm'}
            onClick={() => props.onChangeBasemap('osm')}
          >
            <span>街道</span>
          </button>
        </div>
      </div>

      <div className="mobile-map-hud-bottom">
        <span>
          {hudView.lon.toFixed(2)}°, {hudView.lat.toFixed(2)}° ·{' '}
          {props.mode === '3d' ? `3D 倾角 ${Math.round(hudView.pitch)}°` : '2D 俯视'}
        </span>
      </div>

      <div className="mobile-map-fab-col">
        <div className="mobile-map-toolbar" role="group" aria-label="视角控制">
          <button
            type="button"
            title="适配工程图层或复位全球视角"
            aria-label="全图视角"
            onClick={() => fitVisibleOrGlobe(false)}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M5 15H3v4a2 2 0 0 0 2 2h4v-2H5Zm0-6h2V5h2V3H5a2 2 0 0 0-2 2v4Zm14 10h-4v2h4a2 2 0 0 0 2-2v-4h-2ZM19 3h-4v2h4v4h2V5a2 2 0 0 0-2-2Z" />
            </svg>
            <span>全图</span>
          </button>
          <button
            type="button"
            title="回正正北方向"
            aria-label="正北回正"
            onClick={() => {
              const instance = map.current;
              if (!instance) return;
              withProgrammaticMove(() => {
                (instance as any).easeTo?.({
                  bearing: 0,
                  pitch: props.mode === '3d' ? 22 : 0,
                  duration: 380,
                });
              });
            }}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="m12 2 4.5 10L12 9.5 7.5 12Zm0 20-4.5-10 4.5 2.5 4.5-2.5Z" />
            </svg>
            <span>正北</span>
          </button>
        </div>

        <button
          type="button"
          className="mobile-map-gps-fab"
          disabled={!hasValidGps}
          title="飞往当前 GPS 定位点"
          aria-label="飞往 GPS 位置"
          onClick={flyToGpsLocation}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M12 8a4 4 0 1 0 4 4 4 4 0 0 0-4-4Zm8.94 3A8.99 8.99 0 0 0 13 3.06V1h-2v2.06A8.99 8.99 0 0 0 3.06 11H1v2h2.06A8.99 8.99 0 0 0 11 20.94V23h2v-2.06A8.99 8.99 0 0 0 20.94 13H23v-2Zm-8.94 8a7 7 0 1 1 7-7 7 7 0 0 1-7 7Z" />
          </svg>
        </button>
      </div>
    </div>
  );
}
