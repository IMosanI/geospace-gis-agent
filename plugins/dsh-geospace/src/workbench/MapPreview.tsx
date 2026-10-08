import React, { useEffect, useRef, useState } from 'react';
import { api, download } from './api';
import { mapPreviewInfo, readMapPreview } from './mapPreview.mjs';

type Preview = { id: string; artifact: any; url: string; error: string; loading: boolean };
export function MapPreview({ artifactId, onClose }: { artifactId: string; onClose: () => void }) {
  const [state, setState] = useState<Preview>({ id: artifactId, artifact: null, url: '', error: '', loading: true }), [downloading, setDownloading] = useState(false);
  const [position, setPosition] = useState({ x: 24, y: 56 }), drag = useRef<any>(null), currentId = useRef(artifactId), alive = useRef(true);
  currentId.current = artifactId;
  const current = state.id === artifactId ? state : { id: artifactId, artifact: null, url: '', error: '', loading: true };
  const info = current.artifact ? mapPreviewInfo(current.artifact) : null;
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => {
    const controller = new AbortController(); let active = true, objectUrl = '';
    setState({ id: artifactId, artifact: null, url: '', error: '', loading: true }); setDownloading(false);
    (async () => {
      try {
        const result = await readMapPreview(artifactId, api, controller.signal, (artifact: any) => { if (active) setState({ id: artifactId, artifact, url: '', error: '', loading: true }); });
        if (!active || !result || controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(new Blob([result.bytes], { type: 'image/png' }));
        setState({ id: artifactId, artifact: result.artifact, url: objectUrl, error: '', loading: false });
      } catch (error: any) { if (active && !controller.signal.aborted) setState(prior => ({ ...prior, id: artifactId, error: error.message || '地图预览读取失败', loading: false })); }
    })();
    return () => { active = false; controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [artifactId]);
  async function downloadPrimary() {
    if (downloading || !current.artifact) return;
    const requestedId = artifactId; setDownloading(true);
    try { await download('/v1/artifacts/' + requestedId, 'GIS地图.json'); }
    catch (error: any) { if (alive.current && currentId.current === requestedId) setState(prior => ({ ...prior, error: error.message || '地图下载失败' })); }
    finally { if (alive.current && currentId.current === requestedId) setDownloading(false); }
  }
  return <section className="gs-tool gs-map-preview" role="dialog" aria-label="地图产物预览" style={{ left: position.x, top: position.y }}>
    <header onPointerDown={event => { if ((event.target as HTMLElement).closest('button')) return; drag.current = { x: event.clientX - position.x, y: event.clientY - position.y }; event.currentTarget.setPointerCapture(event.pointerId); }} onPointerMove={event => { if (drag.current) setPosition({ x: Math.max(0, event.clientX - drag.current.x), y: Math.max(0, event.clientY - drag.current.y) }); }} onPointerUp={() => { drag.current = null; }}><span>地图产物预览</span><button onClick={onClose} aria-label="关闭地图预览">×</button></header>
    {info && <div className="gs-map-preview-info"><strong>{info.title}</strong><dl><dt>输出格式</dt><dd>{info.format.toUpperCase()}</dd><dt>所属工程</dt><dd>{info.project}</dd><dt>地图投影</dt><dd>{info.projection}</dd></dl></div>}
    <div className="gs-map-preview-image">{current.loading && <p className="gs-muted" role="status">正在读取地图预览…</p>}{current.url && <img src={current.url} alt={(info?.title || 'GIS 地图') + ' · 产物预览'} title={info?.title || 'GIS 地图'} onError={() => { if (currentId.current === artifactId) setState(prior => ({ ...prior, error: '地图预览图像无法显示，可下载主文件查看' })); }} />}</div>
    {current.error && <p className="gs-error" role="alert">{current.error}</p>}
    <footer><span>PNG 预览 · 主文件保留所选输出格式</span><button className="gs-primary" disabled={!current.artifact || downloading} onClick={downloadPrimary}>{downloading ? '正在下载…' : '下载主格式'}</button></footer>
  </section>;
}
