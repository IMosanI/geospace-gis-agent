import React, { useEffect, useRef } from 'react';
import * as maplibregl from 'maplibre-gl';
import workerSource from 'geospace-map-worker';
import type { Content, Project } from './api';
import { api } from './api';
import { mapPng } from './mapExport.mjs';
import { MapSyncGate,createFitController } from './mapState.mjs';

type Props = { project: Project; contents: Record<string, Content>; fit: string | null; onView: (center: [number, number], zoom: number) => void; onIdentify: (value: Record<string, any>) => void; onError: (message: string) => void; draft?: any; onDrawPoint?: (point: [number,number]) => void; onRegisterExport?: (handler: (()=>Promise<Blob>) | null)=>void };
export function MapPane({ project, contents, fit, onView, onIdentify, onError, draft, onDrawPoint, onRegisterExport }: Props) {
  const element = useRef<HTMLDivElement>(null), map = useRef<any>(null), ready = useRef(false), current = useRef<any>({ project, contents, fit, draft });
  const callbacks = useRef({ onView, onIdentify, onError, onDrawPoint });
  callbacks.current = { onView, onIdentify, onError, onDrawPoint }; current.current = { project, contents, fit, draft };
  const rasterUrls = useRef<Record<string, string>>({});
  const generation = useRef(0),scope=useRef<any>(null),locator=useRef(createFitController());
  function requestSync(){if(!ready.current||!scope.current)return;scope.current.gate.run(sync());}
  function workspaceLayer(instance: any, spec: any) { instance.addLayer(spec,instance.getLayer('drawing-draft-fill') ? 'drawing-draft-fill' : undefined); }
  async function sync() {
    const instance = map.current;
    if (!instance || !ready.current) return;
    const token = ++generation.current;
    const state = current.current,signal=scope.current?.signal;const failures:string[]=[];
    for (const styleLayer of [...instance.getStyle().layers]) if (styleLayer.id.startsWith('gs-')) instance.removeLayer(styleLayer.id);
    for (const name of Object.keys(instance.getStyle().sources)) if (name.startsWith('gs-')) instance.removeSource(name);
    for (const url of Object.values(rasterUrls.current)) URL.revokeObjectURL(url);
    rasterUrls.current = {};
    for (const layer of [...state.project.layers].reverse()) {
      if (token !== generation.current || map.current !== instance) return;
      const content = state.contents[layer.id]; if (!layer.visible || !content) continue;
      const id = 'gs-' + layer.id, s = layer.style;
      if (content.kind === 'vector') {
        instance.addSource(id, { type: 'geojson', data: content.geojson });
        workspaceLayer(instance, { id: id + '-fill', type: 'fill', source: id, filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': s.color, 'fill-opacity': s.opacity } });
        workspaceLayer(instance, { id: id + '-line', type: 'line', source: id, filter: ['!=', ['geometry-type'], 'Point'], paint: { 'line-color': s.outline, 'line-width': s.width, 'line-opacity': s.opacity } });
        workspaceLayer(instance, { id: id + '-point', type: 'circle', source: id, filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-radius': 5, 'circle-color': s.color, 'circle-opacity': s.opacity, 'circle-stroke-color': s.outline, 'circle-stroke-width': s.width } });
      } else if (content.preview_url && content.bounds) {
        try {
          const result = await api('GET', content.preview_url,undefined,signal);
          if (token !== generation.current || !map.current) return;
          const bytes = Uint8Array.from(atob(result.data), c => c.charCodeAt(0));
          const url = URL.createObjectURL(new Blob([bytes], { type: result.media_type })); rasterUrls.current[id] = url;
          const [w, south, e, n] = content.bounds;
          instance.addSource(id, { type: 'image', url, coordinates: [[w, n], [e, n], [e, south], [w, south]] });
          workspaceLayer(instance, { id: id + '-raster', type: 'raster', source: id, paint: { 'raster-opacity': s.opacity } });
        } catch (error: any) { if (token !== generation.current || map.current !== instance) return; failures.push(layer.name);callbacks.current.onError(layer.name + '预览失败：' + (error.message || '请检查栅格资源')); }
      }
    }
    syncDraft();
    if(failures.length)throw new Error("图层预览失败："+failures.join("、")+"。检查后切换图层显隐或底图重新加载，再导出。");
  }
  function syncDraft() {
    const instance = map.current; if (!instance || !ready.current) return;
    const value = current.current.draft;
    const id = 'drawing-draft';
    const names = [id+'-fill',id+'-line',id+'-vertices'];
    if (!value) { for (const name of names) if (instance.getLayer(name)) instance.removeLayer(name); if (instance.getSource(id)) instance.removeSource(id); return; }
    if (instance.getSource(id)) instance.getSource(id).setData(value);
    else {
      instance.addSource(id,{type:'geojson',data:value});
      instance.addLayer({id:names[0],type:'fill',source:id,filter:['==',['geometry-type'],'Polygon'],paint:{'fill-color':'#d2ae6b','fill-opacity':.15}});
      instance.addLayer({id:names[1],type:'line',source:id,paint:{'line-color':'#e4d3a7','line-width':2,'line-dasharray':[2,2]}});
      instance.addLayer({id:names[2],type:'circle',source:id,filter:['==',['geometry-type'],'Point'],paint:{'circle-radius':4,'circle-color':'#ebe4cf','circle-stroke-color':'#9e6e36','circle-stroke-width':1}});
    }
    for (const name of names) instance.moveLayer(name);
  }
  function drawingMode() {
    const instance=map.current; if (!instance) return;
    if (callbacks.current.onDrawPoint) instance.doubleClickZoom.disable(); else instance.doubleClickZoom.enable();
    instance.getCanvas().style.cursor=callbacks.current.onDrawPoint ? 'crosshair' : '';
  }
  function longitude(value: number) { return ((value+180)%360+360)%360-180; }
  function fitCurrent() {
    const state = current.current;
    const bounds = state.fit ? state.contents[state.fit]?.descriptor?.bbox || state.contents[state.fit]?.bounds : null;
    locator.current.fit(state.fit,bounds,ready.current&&Boolean(map.current),(value:number[])=>map.current.fitBounds([[value[0], value[1]], [value[2], value[3]]], { padding: 55, maxZoom: 14, duration: 500 }));
  }
  useEffect(() => {
    if (!element.current) return;
    const exportAbort=new AbortController(),gate=new MapSyncGate();
    scope.current={gate,signal:exportAbort.signal};
    const workerUrl = URL.createObjectURL(new Blob([workerSource], { type: 'text/javascript' }));
    maplibregl.setWorkerUrl(workerUrl);
    const blank = project.view.basemap === 'blank';
    const instance = new maplibregl.Map({ container: element.current, center: project.view.center, zoom: project.view.zoom, preserveDrawingBuffer: true,
      style: { version: 8, sources: blank ? {} : { osm: { type: 'raster', tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], tileSize: 256, attribution: '© OpenStreetMap contributors' } },
        layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#141817' } }, ...(blank ? [] : [{ id: 'osm', type: 'raster', source: 'osm' }])] } as any });
    map.current = instance;
    onRegisterExport?.(async()=>{
      const epoch=await gate.wait({signal:exportAbort.signal});
      if(map.current!==instance||exportAbort.signal.aborted)throw new Error('地图已关闭或工程已切换');
      const blob=await mapPng(instance,{signal:exportAbort.signal}) as Blob;
      if(gate.epoch!==epoch||map.current!==instance||exportAbort.signal.aborted)throw new Error('地图图层正在更新，请完成后重试导出');
      return blob;
    });
    instance.addControl(new maplibregl.NavigationControl(), 'top-right');
    instance.addControl(new maplibregl.ScaleControl(), 'bottom-left');
    instance.on('load', () => { ready.current = true; requestSync();gate.markReady(); fitCurrent(); syncDraft(); drawingMode(); });
    instance.on('moveend', () => { const c = instance.getCenter(); callbacks.current.onView([longitude(c.lng), c.lat], instance.getZoom()); });
    instance.on('click', event => {
      if (callbacks.current.onDrawPoint) { callbacks.current.onDrawPoint([longitude(event.lngLat.lng),event.lngLat.lat]); return; }
      const layers = instance.getStyle().layers.filter(l => l.id.startsWith('gs-') && !l.id.endsWith('-raster')).map(l => l.id);
      const feature = layers.length ? instance.queryRenderedFeatures(event.point, { layers })[0] : null;
      callbacks.current.onIdentify(feature ? feature.properties || {} : { 经度: +event.lngLat.lng.toFixed(6), 纬度: +event.lngLat.lat.toFixed(6) });
    });
    const resize = new ResizeObserver(() => instance.resize()); resize.observe(element.current);
    return () => { exportAbort.abort();gate.close();scope.current=null; onRegisterExport?.(null); ready.current = false; generation.current++; resize.disconnect(); instance.remove(); URL.revokeObjectURL(workerUrl); map.current = null; for (const url of Object.values(rasterUrls.current)) URL.revokeObjectURL(url); rasterUrls.current = {}; };
  }, [project.id, project.view.basemap]);
  useEffect(() => { requestSync(); }, [project.layers, contents]);
  useEffect(() => { fitCurrent(); }, [fit, contents]);
  useEffect(() => { syncDraft(); drawingMode(); }, [draft, onDrawPoint]);
  return <div className="gs-map" ref={element} aria-label="GIS 地图" />;
}
