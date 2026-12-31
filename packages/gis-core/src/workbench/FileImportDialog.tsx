import { useFloatingWindow } from "./useFloatingWindow.tsx";
import React, { useEffect, useRef, useState } from 'react';
import { api } from './api.ts';
import { importEnvelope, uploadTiff } from './file-import.ts';
import {SourceCrs} from './SourceCrs.tsx';
import {CrsName} from './crsNames.tsx';
import {isShp,chooseDirectory,discoverShape,matchFolder} from './shapefile.ts';
import {SpectralPicker} from './SpectralPicker.tsx';
import type {RasterDisplay} from '../contracts.generated.ts';
export function FileImportDialog({ onLibrary,paused,onPause,choices,remaining=0,onNext,panes,activePane,onTarget,targetCrs, file, files: selectedFiles, rebindName, onClose, onImported }: { onLibrary?:(files:File[])=>void;paused?:boolean;onPause?:()=>void;choices?:Record<string,boolean>;remaining?:number;onNext?:()=>void;panes?:{id:string;name:string}[];activePane?:string;onTarget?:(id:string)=>void;targetCrs?:string; file?: File; files?: File[]; rebindName?: string; onClose: () => void; onImported: (result: any) => Promise<void> }) {
  const floatingRef=useRef<HTMLElement>(null), headerProps=useFloatingWindow(floatingRef);
  const [replacement, setReplacement] = useState<File[] | null>(null);
  const customName = useRef(false);
  const folder=useRef<HTMLInputElement>(null);
  const [found,setFound]=useState<File[]|null>(null);
  const chooser = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const trigger = document.activeElement;
    floatingRef.current?.querySelector<HTMLInputElement>('.gs-tool-fields input')?.focus();
    return () => {
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({preventScroll:true});
    };
  }, []);
  const files = replacement ?? selectedFiles ?? (file ? [file] : []);
  const primary = files.find(f => /[.]shp$/i.test(f.name)) || files[0];
  const shape=primary&&isShp(primary);
  const shown=found??files;
  async function supplement(entries?:File[]){
    if(!entries&&!(window as any).showDirectoryPicker){folder.current?.click();return;}
    const abort=abortRef.current;
    setBusy(true);
    try{
      const next=entries?await matchFolder(primary,entries):await chooseDirectory(primary);
      if(!abort?.signal.aborted){setReplacement(next);setBatchOffset(0);setBatchNotice('');}
    }catch(e:any){
      if(!abort?.signal.aborted&&e.name!=='AbortError')setError(e.message);
    }finally{if(!abort?.signal.aborted)setBusy(false);}
  }
  const isCsv = /[.]csv$/i.test(primary?.name || '');
  const [encoding, setEncoding] = useState('utf-8-sig'), [delimiter, setDelimiter] = useState(',');
  const [csvX, setCsvX] = useState(''), [csvY, setCsvY] = useState(''), [skipInvalid, setSkipInvalid] = useState(false);
  const [filter, setFilter] = useState(false), [bbox, setBbox] = useState<string[]>(['', '', '', '']);
  const [csvFilterField,setCsvFilterField]=useState(''),[csvFilterValues,setCsvFilterValues]=useState('');
  const [batch,setBatch]=useState(false),[batchSize,setBatchSize]=useState(10000),[batchOffset,setBatchOffset]=useState(0),[batchNotice,setBatchNotice]=useState('');
  const [progress, setProgress] = useState(0);
  const uploadRef = useRef<string | null>(null);
  const [repair, setRepair] = useState(false);
  const [override, setOverride] = useState(false);
  const [payload, setPayload] = useState<any>(null), [info, setInfo] = useState<any>(null), [name, setName] = useState((primary?.name || '').replace(/([.]gdb)?[.][^.]+$/i, ''));
  const [layer, setLayer] = useState(''), [crs, setCrs] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => {
    const abort = new AbortController(); abortRef.current = abort;
    setFound(null);setProgress(0); setPayload(null); setInfo(null); setError(''); setLayer(''); setCrs(''); setOverride(false); setRepair(false);
    if (!customName.current) setName((primary?.name || '').replace(/([.]gdb)?[.][^.]+$/i, ''));
    (async () => {
      try {
        if (files.length === 1 && /[.]tiff?$/i.test(files[0].name)) {
          const result = await uploadTiff(files[0], abort.signal, api, setProgress);
          if (abort.signal.aborted) { await api('DELETE', '/v1/files/uploads/' + result.uploadId); return; }
          uploadRef.current = result.uploadId; setPayload({ managed: true }); setInfo(result.info); return;
        }
        let parts=files;
        if(shape && !primary.webkitRelativePath && files.length===1){
          parts=await discoverShape(primary,files);
          if(abort.signal.aborted)return;
          if(parts.length>files.length)setFound(parts);
        }
        const envelope = await importEnvelope(parts, abort.signal);
        const body = isCsv ? {...envelope,csv:{encoding,delimiter}} : envelope;
        const result = await api('POST', '/v1/files/inspect', body, abort.signal); if (abort.signal.aborted) return;
        setPayload(body); setInfo(result);
        if (result.kind === 'csv') { setCsvX(result.suggested_x || ''); setCsvY(result.suggested_y || ''); }
        if (result.layers?.length === 1) setLayer(result.layers[0].name); }
      catch (e: any) { if (!abort.signal.aborted) setError(e.message); }
    })();
    return () => {
      abort.abort();
      const id = uploadRef.current; uploadRef.current = null;
      if (id) api('DELETE', '/v1/files/uploads/' + id).catch(() => {});
    };
  }, [file, selectedFiles, replacement, encoding, delimiter]);
  const selected = info?.kind === 'vector' ? info.layers?.find((l: any) => l.name === layer) : info;
  const [convert,setConvert]=useState(false), [resolution,setResolution]=useState(''), [resample,setResample]=useState('');
  const [display,setDisplay]=useState<RasterDisplay|null>(null);
  const source=(crs.trim()||selected?.crs||'').toUpperCase();
  const different=targetCrs&&source&&targetCrs!==source;
  const choice=source+'>'+targetCrs;
  const [remember,setRemember]=useState(false);
  useEffect(()=>{setConvert(choices?.[choice]??false);setRemember(choices?.[choice]!==undefined);},[choice,choices]);
  const bounds = bbox.map(Number);
  const csvError = isCsv && (!csvX || !csvY || csvX === csvY) ? '请选择不同的 X/经度和 Y/纬度字段' : filter && (bbox.some(v => !v.trim()) || bounds.some(v => !Number.isFinite(v)) || !(-180 <= bounds[0] && bounds[0] < bounds[2] && bounds[2] <= 180 && -90 <= bounds[1] && bounds[1] < bounds[3] && bounds[3] <= 90)) ? '请填写有效的 WGS84 筛选范围' : csvFilterField&&!csvFilterValues.trim()?'请填写 CSV 筛选值':batch&&(!Number.isInteger(batchSize)||batchSize<1||batchSize>10000)?'每批要素数需为 1–10000 的整数':'';
  async function importData() {
    const abort = abortRef.current; if (!abort || abort.signal.aborted) return;
    setBusy(true); setError('');
    try {
      if(choices&&different){
        if(remember)choices[choice]=convert;else delete choices[choice];
      }
      if(different&&convert&&resolution&&Number(resolution)<=0)throw new Error('目标分辨率必须大于 0');
      const options = { ...(different&&convert?{target_crs:targetCrs,...(resolution?{resolution:Number(resolution)}:{}),...(resample?{resampling:resample}:{})}:{}), name: name.trim()+(batch?' · 批次'+(Math.floor(batchOffset/batchSize)+1):''), ...(crs.trim() ? { source_crs: crs.trim(), override_source_crs: override } : {}) };
      const result = uploadRef.current
        ? await api('POST', '/v1/files/uploads/' + uploadRef.current + '/finalize', options, abort.signal)
        : await api('POST', '/v1/files/import', { ...payload, ...options, repair_geometry: repair, ...(isCsv ? {csv:{encoding,delimiter,x_field:csvX,y_field:csvY,invalid_rows:skipInvalid?'skip':'error',...(filter?{filter_bounds:bounds}:{}),...(csvFilterField?{filter_field:csvFilterField,filter_values:csvFilterValues.split('\n').map(v=>v.trim()).filter(Boolean)}:{})}} : info?.kind==='vector'?{...(filter?{filter_bounds:bounds}:{}),...(batch?{feature_offset:batchOffset,feature_limit:batchSize}:{})}:{}), ...(layer ? { layer } : {}) }, abort.signal);
      if (abort.signal.aborted) return;
      await onImported({...result,display});
      if(batch&&result.has_more){setBatchOffset(result.next_offset);setBatchNotice('已添加 '+result.descriptor.feature_count+' 个要素；尚有数据，可继续导入下一批。');}
      else if(onNext)onNext();else onClose();
    } catch (e: any) { if (!abort.signal.aborted) setError(e.message); }
    finally { if (!abort.signal.aborted) setBusy(false); }
  }
  if(paused)return null;
  return <section ref={floatingRef} className="gs-tool gs-import" role="dialog" onKeyDown={event => {
    if (event.key === 'Escape' && !event.nativeEvent.isComposing && !event.defaultPrevented) {
      event.stopPropagation();
      if (!busy) (onPause||onClose)();
    }
  }} aria-label={rebindName?'重新绑定图层源文件':'添加GIS文件'}>
    <header {...headerProps}><span>{rebindName?'重新绑定：'+rebindName:'添加 GIS 文件'}</span><button onClick={onPause||onClose} aria-label="关闭数据导入">×</button></header>
    {rebindName&&<p className="gs-description">确认文件后替换此图层的数据源，保留图层名称、顺序与样式。历史分析成果仍保留原数据引用。</p>}
    <p className="gs-description">{shown.map(f => f.name).join('、')} · {(shown.reduce((sum, f) => sum + f.size, 0) / 1024).toFixed(1)} KiB</p>
    <div className="gs-tool-fields"><label><span>图层名称</span><input value={name} onChange={e => {customName.current = Boolean(e.target.value.trim()); setName(e.target.value);}} maxLength={200} /></label>
      {onLibrary&&!rebindName&&(isCsv||info?.layers?.length>1)&&<button type="button" disabled={busy} onClick={()=>onLibrary(files)}>{isCsv?'作为普通表导入或连接属性':'在工程资源中多选子图层'}</button>}
      {isCsv && <>
        <label><span>CSV 编码</span><select aria-label="CSV 编码" value={encoding} onChange={e=>setEncoding(e.target.value)}><option value="utf-8-sig">UTF-8（含 BOM）</option><option value="gb18030">GB18030 / GBK</option></select></label>
        <label><span>CSV 分隔符</span><select aria-label="CSV 分隔符" value={delimiter} onChange={e=>setDelimiter(e.target.value)}><option value=",">逗号</option><option value=";">分号</option><option value={'\t'}>制表符</option></select></label>
      </>}
      {!info && !error && <p className="gs-muted">{progress===100?'上传完成，正在检查栅格并优化读取…':'正在上传和识别文件… '+(progress>0?progress+'%':'')}</p>}
      {info?.auto_tiled&&<small role="status">已自动优化大块栅格，原文件与分辨率不变。</small>}
      {info?.kind === 'vector' && <label><span>文件中的图层</span><select value={layer} onChange={e => { setLayer(e.target.value); setCrs(''); setOverride(false); }}><option value="">选择图层</option>{info.layers.map((l: any) => <option key={l.name} value={l.name}>{l.name} · {l.feature_count < 0 ? '数量待读取' : l.feature_count + ' 要素'}</option>)}</select></label>}
      {selected && <p className="gs-muted">{selected.driver} · 坐标系：{selected.crs ? <CrsName code={selected.crs}/> : '文件未声明'}{info.kind === 'raster' ? ' · ' + info.width + '×' + info.height + ' 像元 / ' + info.count + ' 波段' : ''}</p>}
      {selected?.crs && <label><span><input type="checkbox" checked={override} onChange={e => { setOverride(e.target.checked); setCrs(''); }} />纠正文件声明的源坐标系</span></label>}
      {selected && (!selected.crs || override) && <SourceCrs key={layer} value={crs} onChange={setCrs} bounds={selected.source_bounds} disabled={busy}/>}
      {!rebindName&&panes&&panes.length>1&&<label>目标图面<select value={activePane} onChange={e=>onTarget?.(e.target.value)}>{panes.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>}
      {remaining>0&&<div className="gs-studio-row">
        <small>后续还有 {remaining} 组 · 关闭可暂停</small>
        <button disabled={busy} onClick={onNext}>跳过此项</button>
        <button disabled={busy} onClick={onClose}>清空队列</button>
      </div>}
      {different&&<fieldset><legend>参考系不同 · <CrsName code={source}/> → <CrsName code={targetCrs!}/></legend>
        <label><input type="radio" checked={!convert} onChange={()=>setConvert(false)}/>保留源数据，新建独立图层并动态投影</label>
        <label><input type="radio" checked={convert} onChange={()=>setConvert(true)}/>转换副本至当前图面 <CrsName code={targetCrs!}/></label>
        {convert&&info.kind==='raster'&&<>
          <label>目标分辨率（目标坐标单位）<input type="number" min="0" step="any" placeholder="自动" value={resolution} onChange={e=>setResolution(e.target.value)}/></label>
          <label>重采样<select value={resample} onChange={e=>setResample(e.target.value)}><option value="">自动</option><option value="nearest">最邻近（分类、掩膜）</option><option value="bilinear">双线性</option><option value="cubic">三次卷积</option></select></label>
        </>}
        {remaining>0&&<label><input type="checkbox" checked={remember} onChange={e=>setRemember(e.target.checked)}/>对后续相同参考系的文件沿用此选择</label>}
        {batch&&<small>后续批次沿用本次设置</small>}
      </fieldset>}
      {!rebindName&&info?.spectral&&info.count>=3&&<SpectralPicker info={info.spectral} value={display} onChange={setDisplay}/>}
      {info?.kind === 'csv' && <>
        {[['X / 经度字段',csvX,setCsvX],['Y / 纬度字段',csvY,setCsvY]].map(([label,value,setValue]:any)=><label key={label}><span>{label} *</span><select aria-label={label} value={value} onChange={e=>setValue(e.target.value)}><option value="">选择字段</option>{info.fields.map((field:string)=><option key={field} value={field}>{field}</option>)}</select></label>)}
        <p className="gs-muted">共 {info.row_count} 行。坐标列建议仅供选择，请确认实际源坐标系；含有 WGS84 和其他地图坐标时应选择匹配的列。属性按原始文本保留。</p>
        {csvX&&csvY&&<div className="gs-db-result"><table><thead><tr><th>{csvX}</th><th>{csvY}</th></tr></thead><tbody>{info.preview.map((row:string[],i:number)=><tr key={i}><td>{row[info.fields.indexOf(csvX)]}</td><td>{row[info.fields.indexOf(csvY)]}</td></tr>)}</tbody></table></div>}
        <label><span><input type="checkbox" checked={skipInvalid} onChange={e=>setSkipInvalid(e.target.checked)}/>跳过无效坐标行（导入记录保留数量和行号）</span></label>
        <label><span><input type="checkbox" checked={filter} onChange={e=>setFilter(e.target.checked)}/>按 WGS84 研究范围筛选</span></label>
        {filter&&<fieldset><legend>筛选范围（经纬度，含边界）</legend>{['西','南','东','北'].map((label,i)=><label key={label}><span>{label}</span><input aria-label={'CSV 筛选范围'+label} type="number" step="any" value={bbox[i]} onChange={e=>setBbox(old=>old.map((v,j)=>j===i?e.target.value:v))}/></label>)}</fieldset>}
        {csvError&&<p className="gs-muted">{csvError}</p>}
        <label><span>CSV 属性筛选字段（可选）</span><select aria-label="CSV 属性筛选字段" value={csvFilterField} onChange={e=>setCsvFilterField(e.target.value)}><option value="">不按属性筛选</option>{info.fields.map((field:string)=><option key={field} value={field}>{field}</option>)}</select></label>
        {csvFilterField&&<label><span>精确匹配值（每行一个）</span><textarea aria-label="CSV 属性筛选值" value={csvFilterValues} onChange={e=>setCsvFilterValues(e.target.value)} placeholder="例如 超级市场"/></label>}
        <p className="gs-muted">CSV 最大约 18 MiB / 100000 行；筛选后最多 10000 个点。默认遇到无效行即停止，不会静默丢失记录。</p>
      </>}
      {info?.kind==='vector'&&!/[.](geojson|json)$/i.test(primary?.name||'')&&<>
        <label><input type="checkbox" checked={filter} onChange={e=>{setFilter(e.target.checked);setBatchOffset(0);}}/>按 WGS84 范围选择相交要素</label>
        {filter&&<fieldset><legend>矢量选择范围（非几何裁切）</legend>{['西','南','东','北'].map((label,i)=><label key={label}><span>{label}</span><input aria-label={'矢量筛选范围'+label} type="number" step="any" value={bbox[i]} onChange={e=>{setBbox(old=>old.map((v,j)=>j===i?e.target.value:v));setBatchOffset(0);}}/></label>)}</fieldset>}
        <label><input type="checkbox" checked={batch} disabled={Boolean(rebindName)} onChange={e=>{setBatch(e.target.checked);setBatchOffset(0);}}/>分批导入大矢量（不截断剩余数据）</label>
        {batch&&<label><span>每批要素数</span><input aria-label="每批要素数" type="number" min={1} max={10000} step={1} value={batchSize} onChange={e=>{setBatchSize(Number(e.target.value));setBatchOffset(0);}}/></label>}
        {batchNotice&&<p role="status">{batchNotice}</p>}
      </>}
      {info?.kind === 'vector' && <label><span><input type="checkbox" checked={repair} onChange={e => setRepair(e.target.checked)} />修复无效几何（面要素保留有效面，记录退化线、点及面积差）</span></label>}
      {shape&&<div className="gs-shape-actions">
        {(!info||!selected?.crs)&&<button type="button" disabled={busy||batchOffset>0} onClick={()=>void supplement()}>选择所在文件夹，自动匹配</button>}
        {info?<small role="status">已匹配 {shown.length-1} 个配套文件{!selected?.crs?'，未找到可用坐标系声明。':''}</small>:<small>浏览器需要你先选择 SHP 所在目录，仅导入同名配套文件。</small>}
      </div>}
      {!shape&&<small className="gs-muted">{info?.kind==='raster'?'保留原始分辨率和无效值，地图使用预览。':'矢量转为 WGS84 并保留属性。'}</small>}
    </div>
    {error && <div className="gs-error" role="alert">{error}
      {!info&&<button disabled={busy} onClick={()=>setReplacement([...files])}>重试识别</button>}
      {!busy && batchOffset===0 && (!info || !payload || /[.](geojson|json)$/i.test(primary?.name||'')) && <>
        <input hidden ref={chooser} type="file" multiple accept=".shp,.shx,.dbf,.prj,.cpg,.qpj,.qix,.sbn,.sbx,.geojson,.json,.gpkg,.kml,.gml,.gpx,.fgb,.csv,.zip,.tif,.tiff,.img,.jp2,.dem,.asc" onChange={event => {
          const next = Array.from(event.currentTarget.files||[]);
          if (!next.length) return;
          // Keep the user's label and general preferences. Source-dependent choices
          // must be confirmed against the replacement, not inherited silently.
          setBatchOffset(0); setBatchNotice(''); setBatch(false); setFilter(false);
          setCsvX(''); setCsvY(''); setCsvFilterField(''); setCsvFilterValues('');
          setResolution(''); setResample(''); setDisplay(null); setBbox(['','','','']);
          setError(''); setPayload(null); setInfo(null); setReplacement(next);
          floatingRef.current?.querySelector<HTMLInputElement>('.gs-tool-fields input')?.focus();
        }} />
        <button type="button" onClick={() => chooser.current?.click()}>{/[.](geojson|json)$/i.test(primary?.name||'')?'重新选择 GeoJSON 文件':'重新选择文件（Shapefile 可多选配套文件）'}</button>
      </>}
    </div>}
    {shape&&<input type="file" aria-label="匹配 SHP 配套文件" hidden multiple {...{webkitdirectory:''}} ref={folder} onChange={event=>{
      const entries=Array.from(event.currentTarget.files||[]);event.currentTarget.value='';
      if(entries.length)void supplement(entries);
    }}/>}
    <footer><span>{selected&&!selected.crs&&!crs?'请先选择源坐标系':rebindName?'确认替换前请核对文件与波段':'添加后即可作为分析输入'}</span><button className="gs-primary" disabled={!payload || !selected || !name.trim() || busy || Boolean(csvError) || ((!selected.crs || override) && !/^EPSG:[0-9]{4,6}$/.test(crs.trim()))} onClick={importData}>{busy ? '正在导入…' : rebindName?'确认替换数据源':batchOffset?'继续导入下一批':'添加到工程'}</button></footer>
  </section>;
}
