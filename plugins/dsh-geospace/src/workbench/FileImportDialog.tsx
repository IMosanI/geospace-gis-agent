import React, { useEffect, useState } from 'react';
import { api } from './api';
async function envelope(file: File, signal: AbortSignal) {
  if (file.size > 4 * 1024 * 1024) throw new Error('此导入通路支持4 MiB文件；大文件将使用GIS工作器的数据准备通路。');
  const content_base64 = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    const stop = () => reader.abort(); signal.addEventListener('abort', stop, { once: true });
    const done = () => signal.removeEventListener('abort', stop);
    reader.onload = () => { done(); resolve(String(reader.result).split(',')[1]); };
    reader.onerror = () => { done(); reject(new Error('文件读取失败')); };
    reader.onabort = () => { done(); reject(new Error('文件读取已取消')); };
    if (signal.aborted) { done(); reject(new Error('文件读取已取消')); } else reader.readAsDataURL(file);
  });
  return { filename: file.name, content_base64 };
}
export function FileImportDialog({ file, onClose, onImported }: { file: File; onClose: () => void; onImported: (result: any) => Promise<void> }) {
  const [payload, setPayload] = useState<any>(null), [info, setInfo] = useState<any>(null), [name, setName] = useState(file.name.replace(/[.][^.]+$/, ''));
  const [layer, setLayer] = useState(''), [crs, setCrs] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const [abort] = useState(() => new AbortController());
  useEffect(() => {
    (async () => {
      try { const body = await envelope(file, abort.signal); const result = await api('POST', '/v1/files/inspect', body, abort.signal); if (abort.signal.aborted) return; setPayload(body); setInfo(result); if (result.layers?.length === 1) setLayer(result.layers[0].name); }
      catch (e: any) { if (!abort.signal.aborted) setError(e.message); }
    })();
    return () => abort.abort();
  }, [file]);
  const selected = info?.kind === 'vector' ? info.layers?.find((l: any) => l.name === layer) : info;
  async function importData() {
    setBusy(true); setError('');
    try {
      const result = await api('POST', '/v1/files/import', { ...payload, name: name.trim(), ...(layer ? { layer } : {}), ...(crs.trim() ? { source_crs: crs.trim() } : {}) }, abort.signal);
      if (abort.signal.aborted) return;
      await onImported(result); onClose();
    } catch (e: any) { if (!abort.signal.aborted) setError(e.message); }
    finally { if (!abort.signal.aborted) setBusy(false); }
  }
  return <section className="gs-tool gs-import" role="dialog" aria-label="添加GIS文件">
    <header><span>添加 GIS 文件</span><button onClick={onClose} aria-label="关闭数据导入">×</button></header>
    <p className="gs-description">{file.name} · {(file.size / 1024).toFixed(1)} KiB</p>
    <div className="gs-tool-fields"><label><span>图层名称</span><input value={name} onChange={e => setName(e.target.value)} maxLength={200} /></label>
      {!info && !error && <p className="gs-muted">正在识别文件和坐标系…</p>}
      {info?.kind === 'vector' && <label><span>文件中的图层</span><select value={layer} onChange={e => setLayer(e.target.value)}><option value="">选择图层</option>{info.layers.map((l: any) => <option key={l.name} value={l.name}>{l.name} · {l.feature_count < 0 ? '数量待读取' : l.feature_count + ' 要素'}</option>)}</select></label>}
      {selected && <p className="gs-muted">{selected.driver} · 坐标系：{selected.crs || '文件未声明'}{info.kind === 'raster' ? ' · ' + info.width + '×' + info.height + ' 像元 / ' + info.count + ' 波段' : ''}</p>}
      {selected && !selected.crs && <label><span>实际源坐标系 *</span><input value={crs} onChange={e => setCrs(e.target.value.toUpperCase())} placeholder="例如 EPSG:32648" /></label>}
      <p className="gs-muted">矢量数据会转换到WGS84并保留属性。栅格保留坐标系、NoData与校准信息，规范为GeoTIFF。Shapefile请打包SHP、SHX、DBF及已有PRJ到同一个ZIP。</p>
    </div>
    {error && <p className="gs-error" role="alert">{error}</p>}
    <footer><span>添加后即可作为分析输入</span><button className="gs-primary" disabled={!payload || !selected || !name.trim() || busy || (!selected.crs && !/^EPSG:[0-9]{4,6}$/.test(crs.trim()))} onClick={importData}>{busy ? '正在导入…' : '添加到工程'}</button></footer>
  </section>;
}
