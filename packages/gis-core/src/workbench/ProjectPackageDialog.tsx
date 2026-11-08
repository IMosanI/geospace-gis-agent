import React, { useEffect, useRef, useState } from 'react';
import type { Project } from './api';
import { useFloatingWindow } from './useFloatingWindow';
import { createProjectPackageUpload, projectPackageFilename, projectPackageUrl, validateProjectPackage } from './projectPackage.mjs';

type ImportResult = { project: Project; summary: { layers: number; resources: number; external_resources?:number; missing_resources?:number }; warnings?:string[]; reused: boolean };

export function ProjectPackageDialog({ mode, project, onImported, onClose, onBeforeExport }: {
  mode: 'import' | 'export'; project?: Project | null;
  onImported: (result: ImportResult) => void | Promise<void>; onClose: () => void;
  onBeforeExport?: () => Promise<void>;
}) {
  const floatingRef = useRef<HTMLElement>(null), headerProps = useFloatingWindow(floatingRef);
  const upload = useRef(createProjectPackageUpload());
  const abortRef = useRef<AbortController | null>(null);
  const [file, setFile] = useState<File | null>(null), [name, setName] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [result, setResult] = useState<ImportResult | null>(null), [downloadStarted, setDownloadStarted] = useState(false);
  useEffect(() => () => { abortRef.current?.abort(); }, []);

  function close() { abortRef.current?.abort(); onClose(); }
  function cancelUpload() {
    abortRef.current?.abort(); abortRef.current = null;
    setBusy(false); setError('已停止上传或等待，可重试；已经完成的导入不会被撤销。');
  }
  async function importPackage(event: React.FormEvent) {
    event.preventDefault();
    if (!file || abortRef.current || result) return;
    const abort = new AbortController(); abortRef.current = abort;
    setBusy(true); setError('');
    try {
      const receipt = await upload.current(file, name, abort.signal);
      if (abort.signal.aborted) return;
      await onImported(receipt);
      if (!abort.signal.aborted) setResult(receipt);
    } catch (e: any) {
      if (!abort.signal.aborted) setError(e.message || '打开工程包失败，请重试');
    } finally {
      if (abortRef.current === abort && !abort.signal.aborted) { abortRef.current = null; setBusy(false); }
    }
  }

  async function exportPackage(event: React.MouseEvent<HTMLAnchorElement>) {
    // Keep a trusted native link available when a carrier suppresses the first
    // programmatic download after asynchronous project saving.
    if (downloadStarted) return;
    event.preventDefault();
    if (!project || busy) return;
    const abort = new AbortController(); abortRef.current = abort;
    setBusy(true); setError('');
    try {
      await onBeforeExport?.();
      if (abort.signal.aborted) return;
      const link=document.createElement('a');link.href=projectPackageUrl(project.id);link.download=projectPackageFilename(project.name);link.click();
      setDownloadStarted(true);
    } catch (e:any) { if (!abort.signal.aborted) setError(e.message || '工程尚未保存，请重试'); }
    finally { if (abortRef.current === abort && !abort.signal.aborted) {abortRef.current=null;setBusy(false);} }
  }

  return <section ref={floatingRef} className="gs-tool gs-import gs-project-package" role="dialog" aria-label={mode === 'import' ? '打开工程包' : '保存工程包'}>
    <header {...headerProps}><span>{mode === 'import' ? '打开工程包' : '保存工程包'}</span><button type="button" onClick={close} aria-label="关闭工程包窗口">×</button></header>
    <p className="gs-description">工程包保存当前全部图层、数据和地图视图；不包含会话、历史任务、模型和连接密码。WMS仅保存连接定义，打开后需要重新连接，不包含离线地图像元。</p>
    {mode === 'import' ? <form onSubmit={importPackage}>
      <div className="gs-tool-fields">
        <label><span>工程包文件</span><input type="file" aria-label="工程包文件" accept=".geospace.zip,.zip,.json" disabled={busy} onChange={event => {
          const selected = event.target.files?.[0] || null;
          setResult(null); setError(''); setFile(null);
          // Selecting another file starts a new import identity, even before upload.
          upload.current = createProjectPackageUpload();
          try { if (selected) { validateProjectPackage(selected); setFile(selected); } }
          catch (e: any) { setError(e.message); }
        }} /></label>
        <label><span>新工程名称（可选）</span><input aria-label="新工程名称" maxLength={200} disabled={busy} value={name} placeholder="留空使用包内工程名" onChange={event => { setName(event.target.value); setResult(null); setError(''); upload.current = createProjectPackageUpload(); }} /></label>
        <p className="gs-muted">ZIP最大 2 GiB；旧CCB JSON最大 2 MiB，仅含图层路径，打开后请逐层选择源文件。打开后创建新工程，不覆盖当前工程。上传取消后可使用同一文件和名称重试。</p>
        {file && <p className="gs-muted">{file.name} · {(file.size / (1024 * 1024)).toFixed(1)} MiB</p>}
        {busy && <p role="status">正在上传并检查工程包，请稍候…</p>}
        {result && <p role="status">已打开新工程“{result.project.name}”：{result.summary.layers} 个图层、{result.summary.resources} 份资源。{result.summary.missing_resources?'另有 '+result.summary.missing_resources+' 个旧图层需要选择源文件重新绑定。':''}{result.warnings?.join(' ')}{result.summary.external_resources?'其中 '+result.summary.external_resources+' 份为在线地图引用，请在 GeoServer / WMS 中重新连接。':''}</p>}
      </div>
      {error && <p className="gs-error" role="alert">{error}</p>}
      <footer>{busy ? <button type="button" onClick={cancelUpload}>取消上传</button> : <button type="button" onClick={close}>关闭</button>}<button className="gs-primary" type="submit" disabled={!file || busy || !!result}>{busy ? '正在打开…' : '创建新工程并打开'}</button></footer>
    </form> : <>
      <div className="gs-tool-fields"><p>{project ? '保存工程：' + project.name : '请先打开一个工程。'}</p><p className="gs-muted">下载交由浏览器处理，请在浏览器下载列表查看进度和结果。</p>{downloadStarted && <p role="status">已交给浏览器下载列表；若未开始，请点击“下载工程包”。</p>}</div>
      {error && <p className="gs-error" role="alert">{error}</p>}
      <footer><button type="button" onClick={close}>关闭</button>{project && <a className="gs-primary" href={projectPackageUrl(project.id)} download={projectPackageFilename(project.name)} aria-disabled={busy} onClick={exportPackage}>{busy?'正在保存视图…':downloadStarted?'下载工程包':'保存工程包'}</a>}</footer>
    </>}
  </section>;
}
