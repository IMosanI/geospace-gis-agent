import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ProjectLibrary, MobileMapPane, type MobileBasemap, type MobileMapMode } from '@geospace/gis-core/workbench';
import { StandaloneAssistant } from './StandaloneAssistant';
import { useGeoSpaceTheme } from './theme';
import { ThemeToggleButton } from './ThemeToggleButton';
import {
  emptyPoint, editCoordinate, mapPoint, devicePoint, readCoordinates, makeFieldPoint, needsPointConfirmation,
  rasterLinks, saveViewChange, recentDeviceFix,
} from './mobile-workflows.mjs';

type ViewSelection = Partial<{ basemap: MobileBasemap; mode: MobileMapMode }>;
type ViewConflict = { project: any; desired: ViewSelection };

function describeView(view: ViewSelection) {
  const names = { blank: '离线国界', osm: '街道', satellite: '卫星影像' };
  return [view.mode && (view.mode === '3d' ? '3D 地球' : '2D 平面'), view.basemap && names[view.basemap]]
    .filter(Boolean).join(' · ');
}

interface GeoSpaceAndroidBridge {
  getAppInfo?: () => string;
  getTheme?: () => string;
  setTheme?: (theme: string) => void;
  requestLocation?: (callbackId: string) => void;
  downloadRasterFile?: (projectId: string, layerId: string, variant: string, name: string) => void;
  saveExportFile?: (filename: string, mimeType: string, base64Data: string, callbackId: string) => void;
  openServerSettings?: () => void;
}

function getAndroidBridge(): GeoSpaceAndroidBridge | undefined {
  return (window as any).GeoSpaceAndroid as GeoSpaceAndroidBridge | undefined;
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function invokeAndroidAsync<T = any>(invoke: (callbackId: string) => void, timeoutMs = 15000): Promise<T> {
  return new Promise((resolve, reject) => {
    const win = window as any;
    if (!win.__geospaceAndroidPending) win.__geospaceAndroidPending = new Map<string, (raw: any) => void>();
    win.__geospaceAndroidCallback = (id: string, payloadJson: string) => {
      const handler = win.__geospaceAndroidPending?.get(id);
      if (!handler) return;
      win.__geospaceAndroidPending.delete(id);
      try {
        handler(typeof payloadJson === 'string' ? JSON.parse(payloadJson) : payloadJson);
      } catch {
        handler({ ok: false, error: '无效的 Android 原生回调数据' });
      }
    };
    const callbackId = `cb_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    const timer = setTimeout(() => {
      win.__geospaceAndroidPending?.delete(callbackId);
      reject(new Error('Android 原生操作超时'));
    }, timeoutMs);
    win.__geospaceAndroidPending.set(callbackId, (payload: any) => {
      clearTimeout(timer);
      if (payload?.ok === false) reject(new Error(payload.error || 'Android 原生操作失败'));
      else resolve(payload as T);
    });
    try {
      invoke(callbackId);
    } catch (err: any) {
      clearTimeout(timer);
      win.__geospaceAndroidPending?.delete(callbackId);
      reject(err instanceof Error ? err : new Error(String(err)));
    }
  });
}

async function gisRequest(path: string, method = 'GET', body?: any) {
  const res = await fetch('/api/geospace/request', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ method, path, ...(body !== undefined ? { body } : {}) }),
  });
  const reply = await res.json();
  if (!res.ok || reply.status >= 400) {
    const detail = reply.data?.detail;
    const status = reply.status >= 400 ? reply.status : res.status;
    const message = reply.error || (typeof detail === 'string' ? detail : JSON.stringify(detail)) || `GIS ${status}`;
    throw Object.assign(new Error(message), { status });
  }
  return reply;
}

function normalizeBasemap(value: any): MobileBasemap {
  return value === 'satellite' || value === 'osm' || value === 'blank' ? value : 'blank';
}

export function MobileWorkbench() {
  const androidBridge = getAndroidBridge();
  const [theme, toggleTheme] = useGeoSpaceTheme();
  const [projects, setProjects] = useState<any[]>([]);
  const [projectId, setProjectId] = useState<string>(new URLSearchParams(location.search).get('project_id') || '');
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [context, setContext] = useState<any>(null);
  const [tab, setTab] = useState<'map' | 'assistant' | 'layers'>('map');
  const prevTabRef = useRef(tab);
  const [layerContents, setLayerContents] = useState<Record<string, any>>({});
  const [localPreview, setLocalPreview] = useState(false);
  const localPreviewRef = useRef(false);
  const [viewConflict, setViewConflict] = useState<ViewConflict | null>(null);
  const [mapMode, setMapMode] = useState<MobileMapMode>('3d');
  const [basemap, setBasemap] = useState<MobileBasemap>('blank');
  const [flyToToken, setFlyToToken] = useState(0);
  const [gps, setGps] = useState(emptyPoint);
  const [confirmed, setConfirmed] = useState(false);
  const [locating, setLocating] = useState(false);
  const locationRequest = useRef(0);
  const contextRequest = useRef(0);
  const savingView = useRef(false);
  const [pointName, setPointName] = useState('外业采集点');
  const [pointCategory, setPointCategory] = useState('起降点/巡检点');
  const [mapWarning,setMapWarning] = useState('');
  const [statusMsg, setStatusMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const [mobileDraft, setMobileDraft] = useState<any>(null);
  const [exportFmt, setExportFmt] = useState<Record<string, string>>({});
  const [exportCrs, setExportCrs] = useState<Record<string, string>>({});

  const loadProjects = useCallback(async () => {
    const { data } = await gisRequest('/v1/projects');
    const list = data.projects || [];
    setProjects(list);
    if (!projectId && list.length) setProjectId(list[0].id);
  }, [projectId]);

  const applyProject = useCallback((data: any) => {
    setContext(data);
    if (!localPreviewRef.current) {
      setBasemap(normalizeBasemap(data.view.basemap));
      setMapMode(data.view.mode);
    }
    setProjects(list => list.map(p => p.id === data.id ? {...p, name: data.name} : p));
  }, []);

  const loadContent = useCallback(async (data: any, request: number) => {
    const nextContents: Record<string, any> = {};
    for (const layer of data.layers || []) {
      if (request !== contextRequest.current) return;
      // Raster content is metadata only. Hidden rasters also need provenance for downloads.
      if (!layer.visible && layer.kind !== 'raster') continue;
      try {
        const content = await gisRequest(`/v1/projects/${data.id}/layers/${layer.id}/content`);
        if (content.data) nextContents[layer.id] = content.data;
      } catch {
        // One unavailable layer should not prevent previews for other layers.
      }
    }
    if (request === contextRequest.current) setLayerContents(nextContents);
  }, []);

  const loadContext = useCallback(async (pid: string) => {
    const request = ++contextRequest.current;
    const { data } = await gisRequest(`/v1/projects/${pid}/context?detail=summary`);
    if (request !== contextRequest.current) return;
    applyProject(data);
    await loadContent(data, request);
  }, [applyProject, loadContent]);

  useEffect(() => {
    void loadProjects().catch(e => setErrorMsg(e.message));
  }, [loadProjects]);

  useEffect(() => {
    setLibraryOpen(false);
    setContext(null);
    setViewConflict(null);
    localPreviewRef.current = false;
    setLocalPreview(false);
    setLayerContents({});
    setMobileDraft(null);
    // A fix requested in another project must not become this project's observation.
    locationRequest.current++;
    setLocating(false);
    setGps(emptyPoint());
    setConfirmed(false);
    if (projectId) void loadContext(projectId).catch(e => setErrorMsg(e.message));
    return () => { contextRequest.current++; };
  }, [projectId, loadContext]);

  useEffect(() => {
    const prev = prevTabRef.current;
    prevTabRef.current = tab;
    if (projectId && !savingView.current && prev === 'assistant' && (tab === 'map' || tab === 'layers')) {
      void loadContext(projectId).catch(() => {});
    }
  }, [tab, projectId, loadContext]);

  async function setViewScope(preview: boolean) {
    if (busy || savingView.current || viewConflict) return;
    localPreviewRef.current = preview;
    setLocalPreview(preview);
    setMapWarning('');
    setErrorMsg('');
    if (preview) {
      setStatusMsg('当前为本机临时预览，切换底图和 2D/3D 不修改共享工程。');
      return;
    }
    // Discard preview on return; never silently persist local choices.
    if (!context || context.id !== projectId) return;
    setBusy(true);
    setBasemap(normalizeBasemap(context.view.basemap));
    setMapMode(context.view.mode);
    try {
      await loadContext(projectId);
      setStatusMsg('已读取共享工程视图；此后的切换会保存到工程。');
    } catch (e: any) {
      // No fresh revision obtained. Stay in preview instead of inviting a stale save.
      localPreviewRef.current = true;
      setLocalPreview(true);
      setStatusMsg('');
      setErrorMsg(`无法读取共享视图，请重试（${e.message}）`);
    } finally {
      setBusy(false);
    }
  }

  async function patchProjectView(partial: ViewSelection, reviewedBase?: any) {
    if (busy || savingView.current || (viewConflict && !reviewedBase)) return;
    setErrorMsg('');
    if (!projectId || localPreviewRef.current) {
      if (partial.mode) setMapMode(partial.mode);
      if (partial.basemap) setBasemap(partial.basemap);
      setStatusMsg('仅切换本机预览，没有保存到共享工程。');
      return;
    }
    const base = reviewedBase || context;
    if (!base || base.id !== projectId) {
      setErrorMsg('工程尚未载入，暂时无法保存视图。');
      return;
    }
    savingView.current = true;
    setBusy(true);
    setMapWarning('');
    setStatusMsg('正在保存共享工程视图…');
    const path = `/v1/projects/${projectId}`;
    const request = ++contextRequest.current;
    let refreshProject = base;
    try {
      const result = await saveViewChange(
        base, partial,
        async (body: any) => (await gisRequest(path, 'PATCH', body)).data,
        async () => (await gisRequest(path + '/context?detail=summary')).data,
      );
      refreshProject = result.project;
      applyProject(result.project);
      if (result.conflict) {
        setViewConflict({project: result.project, desired: partial});
        setStatusMsg('');
        setErrorMsg('');
      } else {
        setViewConflict(null);
        setStatusMsg(result.merged ? '工程已在其他端更新，已合并并保存共享视图。' : '已保存共享工程视图。');
      }
    } catch (e: any) {
      // Preserve the reviewed conflict on an error so the user can retry or accept service.
      setStatusMsg('');
      setErrorMsg(`未能确认视图已保存，保留上次读取的设置。请刷新后重试（${e.message}）`);
    } finally {
      // Invalidate any overlapping older context fetch; slow previews don't lock view clicks.
      if (request === contextRequest.current) void loadContent(refreshProject, request);
      savingView.current = false;
      setBusy(false);
    }
  }

  async function acceptServiceView() {
    if (!viewConflict || busy) return;
    setBusy(true);
    setErrorMsg('');
    try {
      await loadContext(projectId);
      setViewConflict(null);
      setStatusMsg('已采用服务端最新视图，没有写入共享工程。');
    } catch (e: any) {
      setErrorMsg(`未能读取服务端最新视图（${e.message}）`);
    } finally {
      setBusy(false);
    }
  }

  async function createQuickProject() {
    const name = `移动外业工程 ${new Date().toLocaleTimeString('zh-CN', { hour12: false })}`;
    setBusy(true);
    setErrorMsg('');
    try {
      const { data } = await gisRequest('/v1/projects', 'POST', { name });
      await loadProjects();
      setProjectId(data.id);
      setStatusMsg(`已新建工程：${data.name}`);
    } catch (e: any) {
      setErrorMsg(e.message);
    } finally {
      setBusy(false);
    }
  }

  function changePoint(next: ReturnType<typeof emptyPoint>) {
    // Manual edits or a map pick take precedence over a pending device callback.
    locationRequest.current++;
    setLocating(false);
    setGps(next);
    setConfirmed(false);
    setStatusMsg('');
    setErrorMsg('');
  }

  async function locateGps() {
    const request = ++locationRequest.current;
    const bridge = getAndroidBridge();
    setLocating(true);
    setConfirmed(false);
    if (gps.source === 'gps') setGps(emptyPoint());
    setErrorMsg('');
    setStatusMsg('正在请求设备定位…');
    try {
      const position = bridge?.requestLocation
        ? await invokeAndroidAsync(callbackId => bridge.requestLocation!(callbackId), 60000)
        : await new Promise((resolve, reject) => {
            if (!navigator.geolocation || !window.isSecureContext) return reject(new Error('浏览器需要 HTTPS 或本机安全来源，局域网 HTTP 请使用 Android 客户端定位'));
            navigator.geolocation.getCurrentPosition(
              ({coords, timestamp}) => resolve({
                lon: coords.longitude, lat: coords.latitude, accuracy: coords.accuracy,
                altitude: coords.altitude, timestamp, provider: 'browser',
              }),
              reject, { enableHighAccuracy: true, timeout: 8000, maximumAge: 0 },
            );
          });
      if (request !== locationRequest.current) return;
      const point = devicePoint(position);
      if (point.capturedAt && !recentDeviceFix(point)) throw new Error('设备返回的定位超过 60 秒或测量时间异常，请重新获取');
      setGps(point);
      setFlyToToken(t => t + 1);
      setStatusMsg(`设备定位成功${point.accuracy !== null ? `（精度 ±${point.accuracy.toFixed(1)} m）` : ''}`);
    } catch (e: any) {
      if (request === locationRequest.current) {
        setStatusMsg('');
        const reason = e?.code === 1 ? '浏览器定位权限未授予，可在站点权限中重新授权' : e?.code === 2 ? '设备未返回可用位置' : e?.code === 3 ? '定位请求超时' : (e?.message || '定位服务未返回有效位置');
        setErrorMsg(`定位失败（${reason}），请重试、手动输入或在地图上选点。`);
      }
    } finally {
      if (request === locationRequest.current) setLocating(false);
    }
  }

  async function saveGpsLayer() {
    if (!projectId || context?.id !== projectId || locating || busy) return;
    setBusy(true);
    setErrorMsg('');
    try {
      const feature = makeFieldPoint(gps, pointName, pointCategory, confirmed);
      const layerTitle = feature.properties.name;
      const fc = { type: 'FeatureCollection', features: [feature] };
      const ds = (await gisRequest('/v1/datasets', 'POST', { name: layerTitle, geojson: fc })).data;
      await gisRequest(`/v1/projects/${projectId}/layers`, 'POST', {
        name: layerTitle,
        resource: { kind: 'dataset', id: ds.id, version: ds.version },
      });
      await loadContext(projectId);
      setStatusMsg(`已将「${layerTitle}」保存到工程图层`);
    } catch (e: any) {
      setErrorMsg(e.message);
    } finally {
      setBusy(false);
    }
  }

  function sendGpsToAssistant() {
    if (!canUsePoint) return;
    setMobileDraft({
      id: `${Date.now()}`,
      text: `请基于外业采集点 "${pointName}"（WGS84: [${gps.lon}, ${gps.lat}]，类别：${pointCategory}）在当前工程执行 1000 米缓冲区分析并汇总周边空间要素情况。`,
    });
    setTab('assistant');
  }

  async function toggleLayerVisibility(layer: any) {
    if (!context) return;
    setBusy(true);
    setErrorMsg('');
    try {
      await gisRequest(`/v1/projects/${projectId}/layers/${layer.id}`, 'PATCH', {
        revision: context.revision,
        visible: !layer.visible,
      });
      await loadContext(projectId);
    } catch (e: any) {
      setErrorMsg(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function downloadLayerExport(layer: any) {
    if (context?.id !== projectId) return;
    if (layer.kind === 'raster' && !layerContents[layer.id]?.descriptor) {
      setErrorMsg('尚未读取栅格属性，请先刷新图层信息再导出。');
      return;
    }
    if (rasterLinks(projectId, layer, layerContents[layer.id]?.descriptor)?.overBudget) {
      setErrorMsg('此栅格超出整图转换上限，请直接下载或先裁剪。');
      return;
    }
    const defaultFmt = layer.kind === 'raster' ? 'cog' : 'gpkg';
    const fmt = exportFmt[layer.id] || defaultFmt;
    const crs = exportCrs[layer.id] || '';
    setBusy(true);
    setErrorMsg('');
    try {
      const reply = await gisRequest(`/v1/projects/${projectId}/layers/${layer.id}/export`, 'POST', {
        format: fmt,
        ...(crs ? { target_crs: crs } : {}),
      });
      let blob: Blob;
      if (reply.encoding === 'base64') {
        const bin = atob(reply.data);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        blob = new Blob([bytes], { type: reply.media_type || 'application/octet-stream' });
      } else {
        const text = typeof reply.data === 'string' ? reply.data : JSON.stringify(reply.data, null, 2);
        blob = new Blob([text], { type: reply.media_type || 'application/geo+json' });
      }
      const extMap: Record<string, string> = {
        geojson: '.geojson',
        gpkg: '.gpkg',
        shapefile: '.zip',
        fgb: '.fgb',
        kml: '.kml',
        csv: '.csv',
        gtiff: '.tif',
        cog: '.tif',
        asc: '.asc',
        png: '.png',
      };
      const filename = `${layer.name || 'layer'}${extMap[fmt] || '.' + fmt}`;
      const mimeType = reply.media_type || (reply.encoding === 'base64' ? 'application/octet-stream' : 'application/geo+json');
      const bridge = getAndroidBridge();
      if (bridge?.saveExportFile) {
        const base64Data =
          reply.encoding === 'base64'
            ? String(reply.data)
            : bytesToBase64(new TextEncoder().encode(typeof reply.data === 'string' ? reply.data : JSON.stringify(reply.data, null, 2)));
        const saved = await invokeAndroidAsync<{ displayPath?: string }>(
          callbackId => bridge.saveExportFile!(filename, mimeType, base64Data, callbackId),
          30000
        );
        setStatusMsg(`已导出 ${layer.name}（${fmt.toUpperCase()}）至 ${saved.displayPath || filename}`);
        return;
      }
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
      setStatusMsg(`已导出 ${layer.name}（${fmt.toUpperCase()}）`);
    } catch (e: any) {
      setErrorMsg(e.message);
    } finally {
      setBusy(false);
    }
  }

  const coordinates = readCoordinates(gps);
  const providers: Record<string, string> = {gps: 'GPS', network: '网络', fused: '融合', browser: '浏览器'};
  const sourceLabel = gps.source === 'gps' ? (providers[gps.provider] ? `设备定位 (${providers[gps.provider]})` : '设备定位') : gps.source === 'map_pick' ? '地图选点' : gps.source === 'manual' ? '手动输入' : '未采集';
  const needsConfirmation = coordinates && needsPointConfirmation(gps);
  const canUsePoint = !!coordinates && !!projectId && context?.id === projectId && !locating && !busy && (!needsConfirmation || confirmed);

  return (
    <div className="mobile-shell">
      <header className="mobile-header">
        <div className="mobile-header-top">
          <div className="mobile-brand-group">
            <strong>GeoSpace</strong>
            <span className="mobile-android-badge">{androidBridge ? 'Android' : '移动 GIS'}</span>
          </div>
          <div className="mobile-header-actions">
            {androidBridge?.openServerSettings && (
              <button type="button" className="mobile-server-btn" onClick={() => androidBridge.openServerSettings?.()}>
                切换服务
              </button>
            )}
            <a className="mobile-desktop-link" href={`/?view=desktop&project_id=${encodeURIComponent(projectId)}`}>
              桌面版
            </a>
            <ThemeToggleButton theme={theme} onToggle={toggleTheme} variant="mobile" />
          </div>
        </div>
        <div className="mobile-project-bar">
          <select aria-label="选择工程" value={projectId} disabled={busy} onChange={e => { setStatusMsg(''); setErrorMsg(''); setProjectId(e.target.value); }}>
            {projects.length === 0 && <option value="">暂无工程</option>}
            {projects.map(p => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <button type="button" className="mobile-tonal-btn" aria-label="工程资源" disabled={busy || !projectId || context?.id !== projectId} onClick={() => setLibraryOpen(true)}>
            资源
          </button>
          <button type="button" className="mobile-tonal-btn" onClick={() => void createQuickProject()} disabled={busy}>
            ＋ 新建
          </button>
        </div>
      </header>

      {libraryOpen && context?.id === projectId && <div className="gs-workbench" style={{display:'contents'}}>
        <ProjectLibrary key={projectId} project={context} contents={layerContents} initialFiles={[]} initialLayers={[]}
          onClose={() => setLibraryOpen(false)} refresh={() => loadContext(projectId)} />
      </div>}

      {(errorMsg || statusMsg) && (
        <div className={errorMsg ? 'mobile-banner error' : 'mobile-banner'} role={errorMsg ? 'alert' : 'status'}>
          <span>{errorMsg || statusMsg}</span>
        </div>
      )}

      <main className="mobile-main">
        {tab === 'map' && (
          <div className="mobile-pane">
            <section className="mobile-map-card" aria-label="移动空间视图">
              <div className="mobile-map-card-head">
                <strong>实时地球视窗 · {context?.layers?.length || 0} 个图层</strong>
                <span className="mobile-tap-chip">点击地球拾取坐标</span>
              </div>
              <div className="mobile-view-scope">
                <label>视图切换范围
                  <select aria-label="视图切换范围" value={!projectId || localPreview ? 'preview' : 'shared'}
                    disabled={!context || busy || !!viewConflict} onChange={e => void setViewScope(e.target.value === 'preview')}>
                    <option value="shared">共享工程设置（持久保存）</option>
                    <option value="preview">本机临时预览（不保存）</option>
                  </select>
                </label>
                <small className="mobile-note">{!projectId || localPreview ? '离开工程或切回共享设置后丢弃临时视图。' : '底图和 2D/3D 切换会同步给工程的其他入口。'}</small>
              </div>
              {viewConflict && <div className="mobile-view-conflict" role="alert">
                <strong>其他端已更改工程视图</strong>
                <small>当前服务端：{describeView(viewConflict.project.view)}</small>
                <small>你的选择：{describeView(viewConflict.desired)}</small>
                <small>重试时会重新校验工程版本；若再次发生同字段冲突，仍须确认。</small>
                <div className="mobile-actions">
                  <button type="button" className="mobile-btn-tonal" disabled={busy} onClick={() => void acceptServiceView()}>采用服务端</button>
                  <button type="button" className="mobile-btn-primary" disabled={busy} onClick={() => void patchProjectView(viewConflict.desired, viewConflict.project)}>按我的选择重新保存</button>
                </div>
              </div>}
              <fieldset className="mobile-map-controls" aria-label="地图视图操作" disabled={busy || !!viewConflict} aria-busy={busy}>
                <MobileMapPane
                  project={context}
                  contents={layerContents}
                  basemap={basemap}
                  mode={mapMode}
                  theme={theme}
                  gps={{
                    lon: coordinates?.[0] ?? null,
                    lat: coordinates?.[1] ?? null,
                    accuracy: gps.accuracy,
                  }}
                  flyToToken={flyToToken}
                  onChangeBasemap={next => void patchProjectView({ basemap: next })}
                  onChangeMode={next => void patchProjectView({ mode: next })}
                  onPickCoordinate={(lon, lat) => changePoint(mapPoint(lon, lat))}
                  onError={setMapWarning}
                />
              </fieldset>
            </section>

            {mapWarning && <small className="mobile-note" role="status">{mapWarning}</small>}
            <section className="mobile-gps-card" aria-label="外业 GPS 采集">
              <div className="mobile-card-head">
                <strong>GPS 外业点采集</strong>
                <span className={gps.accuracy != null ? 'mobile-source-chip is-gps' : 'mobile-source-chip'}>
                  {sourceLabel}
                </span>
              </div>
              <div className="mobile-gps-grid">
                <label className="mobile-field">
                  <span>经度 (Lon)</span>
                  <input value={gps.lon} placeholder="−180 至 180" onChange={e => changePoint(editCoordinate(gps, 'lon', e.target.value))} />
                </label>
                <label className="mobile-field">
                  <span>纬度 (Lat)</span>
                  <input value={gps.lat} placeholder="−90 至 90" onChange={e => changePoint(editCoordinate(gps, 'lat', e.target.value))} />
                </label>
                <label className="mobile-field">
                  <span>点位名称</span>
                  <input value={pointName} onChange={e => setPointName(e.target.value)} />
                </label>
                <label className="mobile-field">
                  <span>业务类别</span>
                  <input value={pointCategory} onChange={e => setPointCategory(e.target.value)} />
                </label>
              </div>
              {!coordinates && <small className="mobile-note">请获取定位、在地图上选点或输入有效的 WGS84 经纬度。</small>}
              {gps.source === 'gps' && gps.capturedAt && <small className="mobile-note">
                设备测量时间：<time dateTime={gps.capturedAt}>{new Date(gps.capturedAt).toLocaleString('zh-CN', {hour12: false})}</time>
                {gps.accuracy !== null ? ` · 精度 ±${gps.accuracy.toFixed(1)} m` : ' · 未提供精度'}
              </small>}
              {gps.source === 'gps' && !gps.capturedAt && <small className="mobile-note">设备未提供测量时间，请核实点位后再保存；采集时间将记为未知。</small>}
              {needsConfirmation && (
                <label className="mobile-confirm">
                  <input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
                  {gps.source === 'gps' ? '确认此设备坐标仍适用，测量时间未知' : `确认${sourceLabel}的坐标无误，不附设备精度`}
                </label>
              )}
              <div className="mobile-actions">
                <button type="button" className="mobile-btn-tonal-gps" onClick={() => void locateGps()} disabled={busy || locating}>
                  {locating ? '定位中…' : '获取 GPS 定位'}
                </button>
                <button
                  type="button"
                  className="mobile-btn-primary"
                  onClick={() => void saveGpsLayer()}
                  disabled={!canUsePoint}
                >
                  保存到工程图层
                </button>
                <button type="button" className="mobile-btn-tonal" onClick={sendGpsToAssistant} disabled={!canUsePoint}>
                  交给助手分析
                </button>
              </div>
            </section>
          </div>
        )}

        {tab === 'assistant' && (
          <div className="mobile-assistant-wrap">
            {context ? (
              <StandaloneAssistant key={context.id} project={context} agentDraft={mobileDraft}
                unconfiguredFallback={
                  <div className="mobile-assistant-help">
                    <small className="mobile-note">尚未配置主模型。请在提供服务的电脑上打开「模型配置」，或先手动采集和查看图层。</small>
                    <div className="mobile-actions">
                      {!androidBridge && ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname) && (
                        <a className="mobile-btn-tonal" href={`/?workspace=model-config&project_id=${encodeURIComponent(projectId)}`}>
                          前往模型配置
                        </a>
                      )}
                      <button type="button" className="mobile-btn-tonal" onClick={() => setTab('map')}>返回地图手动采集</button>
                    </div>
                  </div>
                }
              />
            ) : (
              <p className="mobile-empty">请先在顶部选择或创建一个 GIS 工程。</p>
            )}
          </div>
        )}

        {tab === 'layers' && (
          <div className="mobile-pane">
            {context?.id !== projectId || (context?.layers || []).length === 0 ? (
              <div className="mobile-empty-card">
                <p className="mobile-empty">当前工程暂无图层，可在「地图与 GPS」采集点位或通过 GIS 助手导入数据。</p>
              </div>
            ) : (
              (context?.layers || []).map((layer: any) => {
                const descriptor = layerContents[layer.id]?.descriptor;
                const awaitingRaster = layer.kind === 'raster' && !descriptor;
                const links = awaitingRaster ? null : rasterLinks(projectId, layer, descriptor);
                return <article key={layer.id} className="mobile-layer-card">
                  <div className="mobile-layer-top">
                    <label className="mobile-m3-switch-label">
                      <span className="mobile-m3-switch">
                        <input
                          type="checkbox"
                          checked={Boolean(layer.visible)}
                          disabled={busy}
                          onChange={() => void toggleLayerVisibility(layer)}
                        />
                        <span className="mobile-m3-switch-track" aria-hidden="true">
                          <span className="mobile-m3-switch-thumb" />
                        </span>
                      </span>
                      <strong>{layer.name}</strong>
                    </label>
                    <span className="mobile-kind-chip">
                      {layer.kind === 'raster' ? '栅格' : layer.kind === 'vector' ? '矢量' : 'WMS'}
                    </span>
                  </div>
                  {awaitingRaster && <div className="mobile-actions">
                    <small className="mobile-note">尚未读取栅格属性；暂不提供转换或下载。</small>
                    <button type="button" className="mobile-btn-tonal" disabled={busy} onClick={() => void loadContext(projectId).catch(e => setErrorMsg(e.message))}>刷新图层信息</button>
                  </div>}
                  {links && (
                    <>
                      {androidBridge?.downloadRasterFile ? (
                        <div className="mobile-actions" aria-label={`直接下载 ${layer.name}`}>
                          {links.original && (
                            <button className="mobile-btn-primary" onClick={() => androidBridge.downloadRasterFile!(
                              projectId, layer.id, 'original', layerContents[layer.id]?.descriptor?.provenance?.filename || layer.name,
                            )}>下载原件</button>
                          )}
                          {links.layer && (
                            <button className="mobile-btn-tonal" onClick={() => androidBridge.downloadRasterFile!(
                              projectId, layer.id, 'layer', layer.name,
                            )}>下载图层 TIFF</button>
                          )}
                        </div>
                      ) : androidBridge ? (
                        <small className="mobile-note">此版本 Android 客户端不支持直接下载。请更新客户端，或在已配对的手机浏览器中打开此工程下载。</small>
                      ) : (
                        <div className="mobile-actions" aria-label={`直接下载 ${layer.name}`}>
                          {links.original && (
                            <a className="mobile-btn-primary" href={links.original} target="_blank" rel="noreferrer">下载原件</a>
                          )}
                          {links.layer && (
                            <a className="mobile-btn-tonal" href={links.layer} target="_blank" rel="noreferrer">下载图层 TIFF</a>
                          )}
                        </div>
                      )}
                      <small className="mobile-note">
                        {links.overBudget ? '此栅格超出整图转换上限。可直接下载，或先裁剪后再转换。' :
                          '原件保留上传时的字节。图层 TIFF 使用当前坐标系，含手工校正。'}
                      </small>
                    </>
                  )}
                  {layer.kind !== 'wms' && (layer.kind !== 'raster' || (!!links && !links.overBudget)) && (
                    <div className="mobile-export-row">
                      <select
                        aria-label={`导出格式 ${layer.name}`}
                        value={exportFmt[layer.id] || (layer.kind === 'raster' ? 'cog' : 'gpkg')}
                        onChange={e => setExportFmt(prev => ({ ...prev, [layer.id]: e.target.value }))}
                      >
                        {layer.kind === 'raster' ? (
                          <>
                            <option value="cog">COG (.tif)</option>
                            <option value="gtiff">GeoTIFF (.tif)</option>
                            <option value="asc">ASCII Grid (.asc)</option>
                            <option value="png">PNG 图像</option>
                          </>
                        ) : (
                          <>
                            <option value="gpkg">GeoPackage (.gpkg)</option>
                            <option value="shapefile">Shapefile (.zip)</option>
                            <option value="geojson">GeoJSON (.geojson)</option>
                            <option value="fgb">FlatGeobuf (.fgb)</option>
                            <option value="kml">KML (.kml)</option>
                            <option value="csv">CSV 表格</option>
                          </>
                        )}
                      </select>
                      <select
                        aria-label={`目标坐标系 ${layer.name}`}
                        value={exportCrs[layer.id] || ''}
                        onChange={e => setExportCrs(prev => ({ ...prev, [layer.id]: e.target.value }))}
                      >
                        <option value="">默认坐标系</option>
                        <option value="EPSG:4326">WGS84</option>
                        <option value="EPSG:4490">CGCS2000</option>
                        <option value="EPSG:32650">WGS84 / UTM 50N</option>
                      </select>
                      <button
                        type="button"
                        className="mobile-btn-tonal"
                        onClick={() => void downloadLayerExport(layer)}
                        disabled={busy}
                      >
                        {layer.kind === 'raster' ? '转换导出' : '导出'}
                      </button>
                    </div>
                  )}
                </article>;
              })
            )}
          </div>
        )}
      </main>

      <nav className="mobile-tabs" aria-label="移动导航">
        <button type="button" className={tab === 'map' ? 'active' : ''} disabled={busy} onClick={() => setTab('map')}>
          <span className="mobile-nav-indicator" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2Zm6.93 9h-3.17a15.6 15.6 0 0 0-1.18-5.01A8.03 8.03 0 0 1 18.93 11ZM12 4.04c.83 1.2 1.48 2.95 1.82 4.96h-3.64c.34-2.01.99-3.76 1.82-4.96ZM9.42 5.99A15.6 15.6 0 0 0 8.24 11H5.07a8.03 8.03 0 0 1 4.35-5.01ZM5.07 13h3.17a15.6 15.6 0 0 0 1.18 5.01A8.03 8.03 0 0 1 5.07 13ZM12 19.96c-.83-1.2-1.48-2.95-1.82-4.96h3.64c-.34 2.01-.99 3.76-1.82 4.96ZM14.58 18.01A15.6 15.6 0 0 0 15.76 13h3.17a8.03 8.03 0 0 1-4.35 5.01Z" />
            </svg>
          </span>
          <span className="mobile-nav-label">地图与 GPS</span>
        </button>
        <button type="button" className={tab === 'assistant' ? 'active' : ''} disabled={busy} onClick={() => setTab('assistant')}>
          <span className="mobile-nav-indicator" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="M19 3H5a2 2 0 0 0-2 2v14l4-4h12a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2Zm-6 9.5L11.8 10 9.5 8.8l2.3-1.2L13 5.2l1.2 2.4 2.3 1.2-2.3 1.2Z" />
            </svg>
          </span>
          <span className="mobile-nav-label">GIS 助手</span>
        </button>
        <button type="button" className={tab === 'layers' ? 'active' : ''} disabled={busy} onClick={() => setTab('layers')}>
          <span className="mobile-nav-indicator" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="m11.99 18.54-7.37-5.73L3 14.07l9 7 9-7-1.63-1.27ZM12 16l7.36-5.73L21 9l-9-7-9 7 1.63 1.27Z" />
            </svg>
          </span>
          <span className="mobile-nav-label">图层与导出</span>
        </button>
      </nav>
    </div>
  );
}
