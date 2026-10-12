import React, { useEffect, useRef, useState } from 'react';
import workerSource from 'geospace-browser-worker';
import { browserContract } from '../processing/contract.mjs';
import { executeInWorker } from '../processing/executor.mjs';
import { prepareBrowserJob, draftIdentity, downloadBrowserResult } from '../processing/job.mjs';
import { api, type Tool, type Project, type Content } from './api';

export function BrowserAnalysis({ tool, input, project, contents, name, validation, onBusy, onAccepted }: {
  tool: Tool; input: Record<string, any>; project: Project; contents: Record<string, Content>; name: string; validation: string;
  onBusy: (busy: boolean) => void; onAccepted: () => void;
}) {
  const [phase, setPhase] = useState('idle'), [error, setError] = useState(''), [completed, setCompleted] = useState<any>(null);
  const operation = useRef<AbortController | null>(null);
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
      const result = await executeInWorker(workerSource, job.computation, { signal: abort.signal });
      if (operation.current !== abort || abort.signal.aborted) return;
      setCompleted({ ...job, result }); setPhase('computed');
    } catch (e: any) {
      if (operation.current !== abort) return;
      setError(e.name === 'AbortError' ? '计算已取消，工程未新增成果。' : e.message); setPhase('idle');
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
    <p className="gs-muted">在当前浏览器计算，无需本机 QGIS。最多 8 MiB、{browserContract.limits.vertices.toLocaleString()} 顶点；保存到工程需要 GIS 服务。</p>
    {tool.id === 'vector.intersection' && <p className="gs-muted">浏览器相交支持二维坐标；含高程的三维数据请选择 GIS 服务。</p>}
    {completed && <div className="gs-browser-result" role="status"><strong>{phase === 'saved' ? '已保存到工程' : '计算完成 · 尚未保存'}</strong><span>结果包含 {completed.result.features.length} 个要素</span>
      {completed.result.metadata.calculation_crs && <small>米制计算坐标系：{completed.result.metadata.calculation_crs}</small>}
      <div><button onClick={() => downloadBrowserResult(completed.result, name)}>下载 GeoJSON</button><button className="gs-primary" onClick={save} disabled={phase === 'saving' || phase === 'saved'}>{phase === 'saving' ? '正在保存…' : phase === 'saved' ? '已保存' : '保存到工程'}</button></div>
    </div>}
    {error && <p className="gs-error" role="alert">{error}</p>}
    <footer><span>{phase === 'calculating' ? '浏览器正在计算…' : phase === 'saving' ? '正在验证来源并保存…' : '先计算并查看结果，再保存到工程'}</span>
      {phase === 'calculating' ? <button onClick={() => operation.current?.abort()}>取消计算</button> : <button className="gs-primary" onClick={calculate} disabled={Boolean(validation) || !name.trim() || phase === 'saving'}>{completed ? '重新计算' : '运行分析'}</button>}
    </footer>
  </div>;
}
