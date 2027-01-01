import React, { useEffect, useRef, useState } from 'react';
import {api, type Project} from './api';
import { useFloatingWindow } from './useFloatingWindow';
import { createProjectPackageUpload, projectPackageFilename, projectPackageUrl, validateProjectPackage, researchInputIdentity, researchInputDigest } from './projectPackage.mjs';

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
  const [exportFormat, setExportFormat] = useState<'geospace' | 'qgis' | 'arcgis' | 'research'>('geospace');
  const [models,setModels]=useState<{id:string;graph:{name:string;nodes?:{kind:string;layer_id?:string}[]};revision:number}[]>([]);
  const [modelId,setModelId]=useState(''),[inputApproved,setInputApproved]=useState(false),[loadingModels,setLoadingModels]=useState(false);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const selectedModel=models.find(m=>m.id===modelId);
  const dependencyIds=new Set(selectedModel?.graph.nodes?.filter(n=>n.kind==='input').map(n=>n.layer_id));
  const boundLayers=project?.layers?.filter(l=>dependencyIds.has(l.id))||[];
  const inputNames=boundLayers.map(l=>l.name);
  const inputsAvailable=dependencyIds.size>0&&boundLayers.length===dependencyIds.size;
  const bindingIdentity=researchInputIdentity(boundLayers);
  const [binding,setBinding]=useState<{identity:string;digest:string}|null>(null);
  useEffect(()=>{
    let active=true;setInputApproved(false);setDownloadStarted(false);setBinding(null);
    if(inputsAvailable)researchInputDigest(bindingIdentity).then(digest=>{if(active)setBinding({identity:bindingIdentity,digest});})
      .catch(()=>{if(active)setError('无法校验输入数据版本；请选择本机回环地址（127.0.0.1）或受信 HTTPS 工作台后重试。');});
    return()=>{active=false;};
  },[bindingIdentity,selectedModel?.id,selectedModel?.revision,inputsAvailable]);
  const canExport=Boolean(project&&(!busy)&&(exportFormat!=='research'||selectedModel&&inputsAvailable&&inputApproved&&!loadingModels&&binding?.identity===bindingIdentity));
  useEffect(()=>{
    if(mode!=='export'||exportFormat!=='research'||!project)return;
    const controller=new AbortController();
    setModels([]);setModelId('');setInputApproved(false);setLoadingModels(true);
    api('GET','/v1/projects/'+project.id+'/models',undefined,controller.signal).then((result:any)=>{
      if(!controller.signal.aborted)setModels(result.models);
    }).catch(e=>{if(!controller.signal.aborted)setError(e.message||'无法加载模型');})
      .finally(()=>{if(!controller.signal.aborted)setLoadingModels(false);});
    return()=>controller.abort();
  },[mode,exportFormat,project?.id]);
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
    if(!canExport){event.preventDefault();return;}
    if (downloadStarted) return;
    event.preventDefault();
    if (!project || busy) return;
    const abort = new AbortController(); abortRef.current = abort;
    setBusy(true); setError('');
    try {
      await onBeforeExport?.();
      if (abort.signal.aborted) return;
      const link=document.createElement('a');link.href=projectPackageUrl(project.id, exportFormat,modelId,selectedModel?.revision,binding?.digest);link.download=projectPackageFilename(project.name, exportFormat);link.click();
      setDownloadStarted(true);
    } catch (e:any) { if (!abort.signal.aborted) setError(e.message || '工程尚未保存，请重试'); }
    finally { if (abortRef.current === abort && !abort.signal.aborted) {abortRef.current=null;setBusy(false);} }
  }

  return <section ref={floatingRef} className="gs-tool gs-import gs-project-package" role="dialog" aria-label={mode === 'import' ? '打开工程包' : '保存工程包'}>
    <header {...headerProps}><span>{mode === 'import' ? '打开工程包' : '保存工程包'}</span><button type="button" onClick={close} aria-label="关闭工程包窗口">×</button></header>
    <p className="gs-description">普通快照保存图层、关联数据和地图视图，不包含会话、历史任务、模型和连接密码。工作目录文件、历史版本与回收站仅保留在原工程。研究复算包仅保存所选模型、批准的本地输入，以及存在确切匹配运行时的有限结果统计。WMS仅保存连接定义，打开后需要重新连接，不包含离线地图像元。</p>
    {mode === 'import' ? <form onSubmit={importPackage}>
      <div className="gs-tool-fields">
        <label><span>工程包文件</span><input type="file" aria-label="工程包文件" accept=".geospace.zip,.zip,.qgz,.qgs,.aprx,.mapx,.json" disabled={busy} onChange={event => {
          const selected = event.target.files?.[0] || null;
          setResult(null); setError(''); setFile(null);
          // Selecting another file starts a new import identity, even before upload.
          upload.current = createProjectPackageUpload();
          try { if (selected) { validateProjectPackage(selected); setFile(selected); } }
          catch (e: any) { setError(e.message); }
        }} /></label>
        <label><span>新工程名称（可选）</span><input aria-label="新工程名称" maxLength={200} disabled={busy} value={name} placeholder="留空使用包内工程名" onChange={event => { setName(event.target.value); setResult(null); setError(''); upload.current = createProjectPackageUpload(); }} /></label>
        <p className="gs-muted">普通工程包只恢复图层、关联数据和视图。工作目录文件请另行导入。研究复算包另会导入已绑定的本地分析模型（需要核对后手动运行，不会自动执行）。支持 GeoSpace 工程包（.geospace.zip）、QGIS 工程（.qgz / .qgs / 含相对路径数据的 .zip）、ArcGIS Pro 工程（.aprx / .mapx / 含 FGDB 的 .zip）及旧CCB JSON（最大 2 MiB）。压缩包最大 2 GiB；独立 .qgs/.mapx 最大 8 MiB（需逐层重新绑定本地源文件）。复杂桌面符号与排版将简化或跳过。打开后创建新工程，不覆盖当前工程。上传取消后可使用同一文件和名称重试。</p>
        {file && <p className="gs-muted">{file.name} · {(file.size / (1024 * 1024)).toFixed(1)} MiB</p>}
        {busy && <p role="status">正在上传并检查工程包，请稍候…</p>}
        {result && <p role="status">已打开新工程“{result.project.name}”：{result.summary.layers} 个图层、{result.summary.resources} 份资源。{result.summary.missing_resources ? '另有 ' + result.summary.missing_resources + ' 个图层需要选择源文件重新绑定。' : ''}{result.warnings?.length ? ' ' + result.warnings.join(' ') : ''}{result.summary.external_resources ? ' 其中 ' + result.summary.external_resources + ' 份为在线地图引用，请在 GeoServer / WMS 中重新连接。' : ''}</p>}
      </div>
      {error && <p className="gs-error" role="alert">{error}</p>}
      <footer>{busy ? <button type="button" onClick={cancelUpload}>取消上传</button> : <button type="button" onClick={close}>关闭</button>}<button className="gs-primary" type="submit" disabled={!file || busy || !!result}>{busy ? '正在打开…' : '创建新工程并打开'}</button></footer>
    </form> : <>
      <div className="gs-tool-fields"><p>{project ? '保存工程：' + project.name : '请先打开一个工程。'}</p>
        <label><span>导出格式</span><select aria-label="工程包导出格式" disabled={busy} value={exportFormat} onChange={event => { setExportFormat(event.target.value as 'geospace' | 'qgis' | 'arcgis' | 'research'); setModelId('');setInputApproved(false);setDownloadStarted(false); setError(''); }}>
          <option value="geospace">GeoSpace 工程包（.geospace.zip，图层与视图快照）</option>
          <option value="research">研究复算包（保存的本地模型 + 授权输入）</option>
          <option value="qgis">QGIS 便携工程包（.qgis.zip，含 .qgs 与相对路径数据）</option>
          <option value="arcgis">ArcGIS Pro 便携包（.arcgis.zip，含 .mapx、FGDB 与 .lyrx）</option>
        </select></label>
        {exportFormat === "geospace" && <p className="gs-muted">保存图层与视图，不包含模型、任务历史或对话。如需重跑分析，请另行导出模型并记录输入参数。</p>}
        {exportFormat==='research'&&<>
          <label><span>选择已保存模型</span><select aria-label="研究模型" value={modelId} disabled={busy||loadingModels} onChange={e=>{setModelId(e.target.value);setInputApproved(false);setDownloadStarted(false);}}>
            <option value="">{loadingModels?'正在加载…':models.length?'请选择':'没有已保存模型'}</option>
            {models.map(m=><option key={m.id} value={m.id}>{m.graph.name} · 版本 {m.revision}</option>)}
          </select></label>
          {selectedModel&&<p className="gs-muted">当前模型输入：{inputsAvailable?inputNames.join('、'):'有未绑定或已缺失的图层，请先回模型画板保存有效输入'}。只携带这些绑定图层。</p>}
          <p className="gs-muted">仅支持限定的本地矢量与栅格工具。必须通过画板输入节点绑定图层；外部服务、任意脚本和数据库暂不支持。备注、图层样式、任务历史及对话不会打包。</p>
          <label><input type="checkbox" checked={inputApproved} disabled={busy||!modelId||!inputsAvailable||binding?.identity!==bindingIdentity} onChange={e=>{setInputApproved(e.target.checked);setDownloadStarted(false);}} />确认允许携带该模型引用的实际图层数据（包括数据属性和文件内元数据），已检查无不应导出的敏感内容。</label>
        </>}
        <p className="gs-muted">下载交由浏览器处理，请在浏览器下载列表查看进度和结果。</p>{downloadStarted && <p role="status">已交给浏览器下载列表；若未开始，请点击“下载工程包”。</p>}</div>
      {error && <p className="gs-error" role="alert">{error}</p>}
      <footer><button type="button" onClick={close}>关闭</button>{project && ((exportFormat!=='research'||canExport) ? <a className="gs-primary" href={projectPackageUrl(project.id, exportFormat,modelId,selectedModel?.revision,binding?.digest)} download={projectPackageFilename(project.name, exportFormat)} aria-disabled={!canExport} onClick={exportPackage}>{busy?'正在保存视图…':downloadStarted?'下载工程包':'保存工程包'}</a> : <button className="gs-primary" disabled>{busy?'正在保存视图…':'保存工程包'}</button>)}</footer>
    </>}
  </section>;
}
