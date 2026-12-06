import React, { useCallback, useEffect, useRef, useState } from 'react';
import { MobileMapPane, type MobileBasemap, type MobileMapMode } from '@geospace/gis-core/workbench';
import { StandaloneAssistant } from './StandaloneAssistant';
import { useGeoSpaceTheme } from './theme';
import { ThemeToggleButton } from './ThemeToggleButton';

interface GeoSpaceAndroidBridge {
  getAppInfo?: () => string;
  getTheme?: () => string;
  setTheme?: (theme: string) => void;
  requestLocation?: (callbackId: string) => void;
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
  if (!res.ok) throw new Error(reply?.error || `HTTP ${res.status}`);
  if (reply.status >= 400) {
    throw new Error(
      typeof reply.data?.detail === 'string' ? reply.data.detail : JSON.stringify(reply.data?.detail || `GIS ${reply.status}`)
    );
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
  const [context, setContext] = useState<any>(null);
  const [tab, setTab] = useState<'map' | 'assistant' | 'layers'>('map');
  const prevTabRef = useRef(tab);
  const [layerContents, setLayerContents] = useState<Record<string, any>>({});
  const [mapMode, setMapMode] = useState<MobileMapMode>('3d');
  const [basemap, setBasemap] = useState<MobileBasemap>('blank');
  const [flyToToken, setFlyToToken] = useState(0);
  const [gps, setGps] = useState<{ lon: string; lat: string; accuracy: number | null; altitude?: number | null; source: string }>({
    lon: '116.0200',
    lat: '29.0200',
    accuracy: null,
    altitude: null,
    source: '默认坐标',
  });
  const [pointName, setPointName] = useState('外业采集点');
  const [pointCategory, setPointCategory] = useState('起降点/巡检点');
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

  const loadContext = useCallback(async (pid: string) => {
    if (!pid) {
      setContext(null);
      setLayerContents({});
      return;
    }
    const { data } = await gisRequest(`/v1/projects/${pid}/context?detail=summary`);
    setContext(data);
    if (data?.view?.basemap) {
      setBasemap(normalizeBasemap(data.view.basemap));
    }
    const nextContents: Record<string, any> = {};
    for (const layer of data.layers || []) {
      if (!layer.visible) continue;
      try {
        const content = await gisRequest(`/v1/projects/${pid}/layers/${layer.id}/content`);
        if (content.data) nextContents[layer.id] = content.data;
      } catch {
        // Ignore single layer fetch error during mobile preview
      }
    }
    setLayerContents(nextContents);
  }, []);

  useEffect(() => {
    void loadProjects().catch(e => setErrorMsg(e.message));
  }, [loadProjects]);

  useEffect(() => {
    if (projectId) void loadContext(projectId).catch(e => setErrorMsg(e.message));
  }, [projectId, loadContext]);

  useEffect(() => {
    const prev = prevTabRef.current;
    prevTabRef.current = tab;
    if (projectId && prev === 'assistant' && (tab === 'map' || tab === 'layers')) {
      void loadContext(projectId).catch(() => {});
    }
  }, [tab, projectId, loadContext]);

  async function patchProjectView(partial: Partial<{ basemap: MobileBasemap; mode: MobileMapMode }>) {
    if (!projectId || !context) return;
    try {
      const { data } = await gisRequest(`/v1/projects/${projectId}`, 'PATCH', {
        revision: context.revision,
        view: { ...context.view, ...partial },
      });
      setContext((prev: any) => (prev ? { ...prev, ...data, layers: prev.layers } : data));
    } catch {
      // Keep optimistic mobile UI state even when concurrent revision changes occur
    }
  }

  function handleBasemapChange(next: MobileBasemap) {
    setBasemap(next);
    setStatusMsg('');
    void patchProjectView({ basemap: next });
  }

  function handleModeChange(next: MobileMapMode) {
    setMapMode(next);
    void patchProjectView({ mode: next });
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

  function locateGps() {
    setErrorMsg('');
    const bridge = getAndroidBridge();
    if (bridge?.requestLocation) {
      setStatusMsg('正在请求 Android 原生 GPS / 定位服务…');
      void invokeAndroidAsync<{
        lon: number;
        lat: number;
        accuracy?: number | null;
        altitude?: number | null;
        provider?: string;
      }>(callbackId => bridge.requestLocation!(callbackId), 15000)
        .then(pos => {
          const acc = pos.accuracy != null && Number.isFinite(Number(pos.accuracy)) ? Math.round(Number(pos.accuracy)) : null;
          const alt = pos.altitude != null && Number.isFinite(Number(pos.altitude)) ? Math.round(Number(pos.altitude)) : null;
          setGps({
            lon: Number(pos.lon).toFixed(6),
            lat: Number(pos.lat).toFixed(6),
            accuracy: acc,
            altitude: alt,
            source: `Android 定位 (${pos.provider || 'gps'})`,
          });
          setFlyToToken(t => t + 1);
          setStatusMsg(
            `原生定位成功${acc !== null ? `（精度 ±${acc} m` : ''}${alt !== null ? `${acc !== null ? '，' : '（'}高程 ${alt} m` : ''}${acc !== null || alt !== null ? '）' : ''}`
          );
        })
        .catch((err: any) => {
          setStatusMsg(`未能获取原生定位（${err.message}），可手动调整下方经纬度`);
        });
      return;
    }
    if (!navigator.geolocation) {
      setStatusMsg('当前环境不支持浏览器 Geolocation API，可直接输入经纬度');
      return;
    }
    setStatusMsg('正在请求 GPS / 定位服务…');
    navigator.geolocation.getCurrentPosition(
      pos => {
        setGps({
          lon: pos.coords.longitude.toFixed(6),
          lat: pos.coords.latitude.toFixed(6),
          accuracy: Math.round(pos.coords.accuracy),
          altitude: pos.coords.altitude != null ? Math.round(pos.coords.altitude) : null,
          source: '设备定位 (GPS)',
        });
        setFlyToToken(t => t + 1);
        setStatusMsg(`定位成功（精度 ±${Math.round(pos.coords.accuracy)} m）`);
      },
      err => {
        setStatusMsg(`未能自动获取定位（${err.message}），可手动调整下方经纬度`);
      },
      { enableHighAccuracy: true, timeout: 8000 }
    );
  }

  async function saveGpsLayer() {
    if (!projectId) {
      setErrorMsg('请先选择或创建一个工程');
      return;
    }
    const lon = Number(gps.lon);
    const lat = Number(gps.lat);
    if (!Number.isFinite(lon) || !Number.isFinite(lat) || lon < -180 || lon > 180 || lat < -90 || lat > 90) {
      setErrorMsg('请输入有效的 WGS84 经度 [-180,180] 与纬度 [-90,90]');
      return;
    }
    setBusy(true);
    setErrorMsg('');
    try {
      const layerTitle = pointName.trim() || '外业定位点';
      const fc = {
        type: 'FeatureCollection',
        features: [
          {
            type: 'Feature',
            geometry: { type: 'Point', coordinates: [lon, lat] },
            properties: {
              name: layerTitle,
              category: pointCategory.trim() || 'field_point',
              accuracy_m: gps.accuracy,
              captured_at: new Date().toISOString(),
            },
          },
        ],
      };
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

  const gpsLonNum = gps.lon.trim() === '' ? null : Number(gps.lon);
  const gpsLatNum = gps.lat.trim() === '' ? null : Number(gps.lat);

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
            <a className="mobile-desktop-link" href={`/?project_id=${encodeURIComponent(projectId)}`}>
              桌面版
            </a>
            <ThemeToggleButton theme={theme} onToggle={toggleTheme} variant="mobile" />
          </div>
        </div>
        <div className="mobile-project-bar">
          <select aria-label="选择工程" value={projectId} onChange={e => setProjectId(e.target.value)}>
            {projects.length === 0 && <option value="">暂无工程</option>}
            {projects.map(p => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <button type="button" className="mobile-tonal-btn" onClick={() => void createQuickProject()} disabled={busy}>
            ＋ 新建
          </button>
        </div>
      </header>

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
              <MobileMapPane
                project={context}
                contents={layerContents}
                basemap={basemap}
                mode={mapMode}
                theme={theme}
                gps={{
                  lon: gpsLonNum !== null && Number.isFinite(gpsLonNum) ? gpsLonNum : null,
                  lat: gpsLatNum !== null && Number.isFinite(gpsLatNum) ? gpsLatNum : null,
                  accuracy: gps.accuracy,
                }}
                flyToToken={flyToToken}
                onChangeBasemap={handleBasemapChange}
                onChangeMode={handleModeChange}
                onPickCoordinate={(lon, lat) =>
                  setGps(prev => ({ ...prev, lon: lon.toFixed(6), lat: lat.toFixed(6), source: '地球点选' }))
                }
                onError={msg => setStatusMsg(msg)}
              />
            </section>

            <section className="mobile-gps-card" aria-label="外业 GPS 采集">
              <div className="mobile-card-head">
                <strong>GPS 外业点采集</strong>
                <span className={gps.accuracy != null ? 'mobile-source-chip is-gps' : 'mobile-source-chip'}>
                  {gps.source}
                </span>
              </div>
              <div className="mobile-gps-grid">
                <label className="mobile-field">
                  <span>经度 (Lon)</span>
                  <input value={gps.lon} onChange={e => setGps(p => ({ ...p, lon: e.target.value }))} />
                </label>
                <label className="mobile-field">
                  <span>纬度 (Lat)</span>
                  <input value={gps.lat} onChange={e => setGps(p => ({ ...p, lat: e.target.value }))} />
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
              <div className="mobile-actions">
                <button type="button" className="mobile-btn-tonal-gps" onClick={locateGps} disabled={busy}>
                  获取 GPS 定位
                </button>
                <button
                  type="button"
                  className="mobile-btn-primary"
                  onClick={() => void saveGpsLayer()}
                  disabled={busy || !projectId}
                >
                  保存到工程图层
                </button>
                <button type="button" className="mobile-btn-tonal" onClick={sendGpsToAssistant} disabled={!projectId}>
                  交给助手分析
                </button>
              </div>
            </section>
          </div>
        )}

        {tab === 'assistant' && (
          <div className="mobile-assistant-wrap">
            {context ? (
              <StandaloneAssistant key={context.id} project={context} agentDraft={mobileDraft} />
            ) : (
              <p className="mobile-empty">请先在顶部选择或创建一个 GIS 工程。</p>
            )}
          </div>
        )}

        {tab === 'layers' && (
          <div className="mobile-pane">
            {(context?.layers || []).length === 0 ? (
              <div className="mobile-empty-card">
                <p className="mobile-empty">当前工程暂无图层，可在「地图与 GPS」采集点位或通过 GIS 助手导入数据。</p>
              </div>
            ) : (
              (context?.layers || []).map((layer: any) => (
                <article key={layer.id} className="mobile-layer-card">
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
                  {layer.kind !== 'wms' && (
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
                        <option value="EPSG:4326">EPSG:4326 (WGS84)</option>
                        <option value="EPSG:4490">EPSG:4490 (CGCS2000)</option>
                        <option value="EPSG:32650">EPSG:32650 (UTM 50N)</option>
                      </select>
                      <button
                        type="button"
                        className="mobile-btn-tonal"
                        onClick={() => void downloadLayerExport(layer)}
                        disabled={busy}
                      >
                        导出
                      </button>
                    </div>
                  )}
                </article>
              ))
            )}
          </div>
        )}
      </main>

      <nav className="mobile-tabs" aria-label="移动导航">
        <button type="button" className={tab === 'map' ? 'active' : ''} onClick={() => setTab('map')}>
          <span className="mobile-nav-indicator" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2Zm6.93 9h-3.17a15.6 15.6 0 0 0-1.18-5.01A8.03 8.03 0 0 1 18.93 11ZM12 4.04c.83 1.2 1.48 2.95 1.82 4.96h-3.64c.34-2.01.99-3.76 1.82-4.96ZM9.42 5.99A15.6 15.6 0 0 0 8.24 11H5.07a8.03 8.03 0 0 1 4.35-5.01ZM5.07 13h3.17a15.6 15.6 0 0 0 1.18 5.01A8.03 8.03 0 0 1 5.07 13ZM12 19.96c-.83-1.2-1.48-2.95-1.82-4.96h3.64c-.34 2.01-.99 3.76-1.82 4.96ZM14.58 18.01A15.6 15.6 0 0 0 15.76 13h3.17a8.03 8.03 0 0 1-4.35 5.01Z" />
            </svg>
          </span>
          <span className="mobile-nav-label">地图与 GPS</span>
        </button>
        <button type="button" className={tab === 'assistant' ? 'active' : ''} onClick={() => setTab('assistant')}>
          <span className="mobile-nav-indicator" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="M19 3H5a2 2 0 0 0-2 2v14l4-4h12a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2Zm-6 9.5L11.8 10 9.5 8.8l2.3-1.2L13 5.2l1.2 2.4 2.3 1.2-2.3 1.2Z" />
            </svg>
          </span>
          <span className="mobile-nav-label">GIS 助手</span>
        </button>
        <button type="button" className={tab === 'layers' ? 'active' : ''} onClick={() => setTab('layers')}>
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
