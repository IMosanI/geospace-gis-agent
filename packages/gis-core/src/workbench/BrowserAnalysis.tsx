import React, { useEffect, useRef, useState } from 'react';
import workerSource from 'geospace-browser-worker';
import wasmWorkerSource from 'geospace-wasm-worker';
import { contractFor } from '../processing/contract.mjs';
import { loadWasmAsset } from '../processing/asset.mjs';
import { executeInWorker } from '../processing/executor.mjs';
import { executeWasmInWorker } from '../processing/wasm-executor.mjs';
import { prepareBrowserJob, draftIdentity, downloadBrowserResult } from '../processing/job.mjs';
import { api, type Tool, type Project, type Content } from './api';
import { RasterBrowserAnalysis } from './RasterBrowserAnalysis';

function VectorBrowserAnalysis({ tool, input, project, contents, name, validation, onBusy, onAccepted }: {
  tool: Tool; input: Record<string, any>; project: Project; contents: Record<string, Content>; name: string; validation: string;
  onBusy: (busy: boolean) => void; onAccepted: () => void;
}) {
  const [phase, setPhase] = useState('idle'), [error, setError] = useState(''), [completed, setCompleted] = useState<any>(null);
  const operation = useRef<AbortController | null>(null);
  const engine = contractFor(tool);
  const identity = draftIdentity(tool, input, project, name);
  useEffect(() => {
    setCompleted(null); setError(''); setPhase('idle'); onBusy(false);
    return () => { operation.current?.abort(); operation.current = null; };
  }, [identity]);
  useEffect(() => () => onBusy(false), []);
  async function calculate() {
    if (validation || !name.trim() || operation.current) return;
    const abort = new AbortController(); operation.current = abort;
    setPhase('calculating'); setError(''); setCompleted(null); onBusy(true);
    try {
      const job = prepareBrowserJob(tool, input, project, contents, name, crypto.randomUUID());
      const wasm = engine.id === 'browser-geolibre';
      let payload = job.computation;
      if (wasm) { setPhase('loading'); const wasmBytes = await loadWasmAsset(abort.signal); payload = { job: job.computation, wasmBytes }; }
      if (operation.current !== abort || abort.signal.aborted) return;
      setPhase('calculating');
      const result = await (wasm ? executeWasmInWorker : executeInWorker)(wasm ? wasmWorkerSource : workerSource, payload, { signal: abort.signal, timeoutMs: engine.limits.timeout_ms });
      if (operation.current !== abort || abort.signal.aborted) return;
      setCompleted({ ...job, result }); setPhase('computed');
    } catch (e: any) {
      if (operation.current !== abort) return;
      setError(e.name === 'AbortError' ? '计算已取消，工程未新增成果。' : e.name === 'TimeoutError' ? '引擎加载超时，请检查连接后重试。' : /^(fetch failed|Failed to fetch)$/i.test(e.message) ? '引擎加载失败，请检查 DSH 连接后重试。' : e.message); setPhase('idle');
    } finally { if (operation.current === abort) { operation.current = null; onBusy(false); } }
  }
  async function save() {
    if (!completed || operation.current) return;
    const abort = new AbortController(); operation.current = abort;
    setPhase('saving'); setError(''); onBusy(true);
    try {
      await api('POST', '/v1/projects/' + completed.project_id + '/browser-results', { ...completed.publication, geojson: completed.result }, abort.signal, 30000);
      if (operation.current !== abort || abort.signal.aborted) return;
      setPhase('saved'); onAccepted();
    } catch (e: any) {
      if (operation.current === abort && !abort.signal.aborted) { setError(e.message + '；计算结果仍可下载。'); setPhase('computed'); }
    } finally { if (operation.current === abort) { operation.current = null; onBusy(false); } }
  }
  return <div className="gs-browser-analysis">
    <p className="gs-muted">在当前浏览器计算，无需本机 QGIS。最多 8 MiB、{engine.limits.vertices.toLocaleString()} 顶点；保存到工程需要 GIS 服务。</p>
    {engine.id === 'browser-geolibre' && <p className="gs-muted">首次运行加载插件内置引擎（约 24 MB），随后复用；不从外部网站下载。</p>}
    {tool.version === '1.0.0' && tool.id.startsWith('vector.') && <p className="gs-muted">二维经纬度平面分析，支持空结果；不计算米制面积或距离。</p>}
    {tool.id === 'vector.intersection' && <p className="gs-muted">浏览器相交支持二维坐标；含高程的三维数据请选择 GIS 服务。</p>}
    {completed && <div className="gs-browser-result" role="status"><strong>{phase === 'saved' ? '已保存到工程' : '计算完成 · 尚未保存'}</strong><span>结果包含 {completed.result.features.length} 个要素</span>
      {completed.result.metadata.calculation_crs && <small>{tool.id === 'vector.buffer' ? '米制计算坐标系' : '计算坐标系'}：{completed.result.metadata.calculation_crs}</small>}
      <div><button onClick={() => downloadBrowserResult(completed.result, name)}>下载 GeoJSON</button><button className="gs-primary" onClick={save} disabled={phase === 'saving' || phase === 'saved'}>{phase === 'saving' ? '正在保存…' : phase === 'saved' ? '已保存' : '保存到工程'}</button></div>
    </div>}
    {error && <p className="gs-error" role="alert">{error}</p>}
    <footer><span>{phase === 'loading' ? '正在加载内置 WASM 引擎…' : phase === 'calculating' ? '浏览器正在计算…' : phase === 'saving' ? '正在验证来源并保存…' : '先计算并查看结果，再保存到工程'}</span>
      {['loading','calculating'].includes(phase) ? <button onClick={() => operation.current?.abort()}>取消计算</button> : <button className="gs-primary" onClick={calculate} disabled={Boolean(validation) || !name.trim() || phase === 'saving'}>{completed ? '重新计算' : '运行分析'}</button>}
    </footer>
  </div>;
}
export function BrowserAnalysis(props: React.ComponentProps<typeof VectorBrowserAnalysis>) {
  return contractFor(props.tool)?.kind === 'raster' ? <RasterBrowserAnalysis {...props}/> : <VectorBrowserAnalysis {...props}/>;
}
