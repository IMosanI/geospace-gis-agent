import React, { useEffect, useRef, useState } from 'react';
import { api } from './api';
import { importEnvelope } from './file-import';
export function FileImportDialog({ file, files: selectedFiles, onClose, onImported }: { file?: File; files?: File[]; onClose: () => void; onImported: (result: any) => Promise<void> }) {
  const files = selectedFiles || (file ? [file] : []);
  const primary = files.find(f => /[.]shp$/i.test(f.name)) || files[0];
  const [repair, setRepair] = useState(false);
  const [override, setOverride] = useState(false);
  const [payload, setPayload] = useState<any>(null), [info, setInfo] = useState<any>(null), [name, setName] = useState((primary?.name || '').replace(/[.][^.]+$/, ''));
  const [layer, setLayer] = useState(''), [crs, setCrs] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => {
    const abort = new AbortController(); abortRef.current = abort;
    setPayload(null); setInfo(null); setError(''); setLayer(''); setCrs(''); setOverride(false); setRepair(false);
    setName((primary?.name || '').replace(/[.][^.]+$/, ''));
    (async () => {
      try { const body = await importEnvelope(files, abort.signal); const result = await api('POST', '/v1/files/inspect', body, abort.signal); if (abort.signal.aborted) return; setPayload(body); setInfo(result); if (result.layers?.length === 1) setLayer(result.layers[0].name); }
      catch (e: any) { if (!abort.signal.aborted) setError(e.message); }
    })();
    return () => abort.abort();
  }, [file, selectedFiles]);
  const selected = info?.kind === 'vector' ? info.layers?.find((l: any) => l.name === layer) : info;
  async function importData() {
    const abort = abortRef.current; if (!abort || abort.signal.aborted) return;
    setBusy(true); setError('');
    try {
      const result = await api('POST', '/v1/files/import', { ...payload, repair_geometry: repair, name: name.trim(), ...(layer ? { layer } : {}), ...(crs.trim() ? { source_crs: crs.trim(), override_source_crs: override } : {}) }, abort.signal);
      if (abort.signal.aborted) return;
      await onImported(result); onClose();
    } catch (e: any) { if (!abort.signal.aborted) setError(e.message); }
    finally { if (!abort.signal.aborted) setBusy(false); }
  }
  return <section className="gs-tool gs-import" role="dialog" aria-label="添加GIS文件">
    <header><span>添加 GIS 文件</span><button onClick={onClose} aria-label="关闭数据导入">×</button></header>
    <p className="gs-description">{files.map(f => f.name).join('、')} · {(files.reduce((sum, f) => sum + f.size, 0) / 1024).toFixed(1)} KiB</p>
    <div className="gs-tool-fields"><label><span>图层名称</span><input value={name} onChange={e => setName(e.target.value)} maxLength={200} /></label>
      {!info && !error && <p className="gs-muted">正在识别文件和坐标系…</p>}
      {info?.kind === 'vector' && <label><span>文件中的图层</span><select value={layer} onChange={e => { setLayer(e.target.value); setCrs(''); setOverride(false); }}><option value="">选择图层</option>{info.layers.map((l: any) => <option key={l.name} value={l.name}>{l.name} · {l.feature_count < 0 ? '数量待读取' : l.feature_count + ' 要素'}</option>)}</select></label>}
      {selected && <p className="gs-muted">{selected.driver} · 坐标系：{selected.crs || '文件未声明'}{info.kind === 'raster' ? ' · ' + info.width + '×' + info.height + ' 像元 / ' + info.count + ' 波段' : ''}</p>}
      {selected?.crs && <label><span><input type="checkbox" checked={override} onChange={e => { setOverride(e.target.checked); setCrs(''); }} />纠正文件声明的源坐标系</span></label>}
      {selected && (!selected.crs || override) && <label><span>实际源坐标系 *</span><input value={crs} onChange={e => setCrs(e.target.value.toUpperCase())} placeholder="例如 EPSG:32648" /></label>}
      {info?.kind === 'vector' && <label><span><input type="checkbox" checked={repair} onChange={e => setRepair(e.target.checked)} />修复无效几何与边界浮点残差（保留修复计数）</span></label>}
      <p className="gs-muted">矢量数据会转换到WGS84并保留属性。栅格保留坐标系、NoData与校准信息，规范为GeoTIFF。Shapefile可直接同时选择同名SHP、SHX、DBF及已有PRJ、CPG，也支持ZIP。源坐标系是文件坐标的实际含义，与工程显示坐标系无关；仅在已确认声明错误时纠正。</p>
    </div>
    {error && <p className="gs-error" role="alert">{error}</p>}
    <footer><span>添加后即可作为分析输入</span><button className="gs-primary" disabled={!payload || !selected || !name.trim() || busy || ((!selected.crs || override) && !/^EPSG:[0-9]{4,6}$/.test(crs.trim()))} onClick={importData}>{busy ? '正在导入…' : '添加到工程'}</button></footer>
  </section>;
}
