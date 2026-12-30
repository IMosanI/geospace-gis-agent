import {useDockedPanel} from './WorkspaceViews';
import { useFloatingWindow } from "./useFloatingWindow";
import React, { useEffect, useRef, useState } from 'react';
import { api, download } from './api';
import { mapPreviewInfo, readMapPreview } from './mapPreview.mjs';

type Preview = { id: string; artifact: any; url: string; error: string; loading: boolean };
export function MapPreview({ artifactId, onClose }: { artifactId: string; onClose: () => void }) {
 const docked=useDockedPanel();
  const floatingRef=useRef<HTMLElement>(null), headerProps=useFloatingWindow(floatingRef);
  const [state, setState] = useState<Preview>({ id: artifactId, artifact: null, url: '', error: '', loading: true }), [downloading, setDownloading] = useState(false);
  const [zoom,setZoom]=useState(1);
  const imageViewport=useRef<HTMLDivElement>(null);
  const [position] = useState({ x: 24, y: 56 }), currentId = useRef(artifactId), alive = useRef(true);
  currentId.current = artifactId;
  const current = state.id === artifactId ? state : { id: artifactId, artifact: null, url: '', error: '', loading: true };
  const info = current.artifact ? mapPreviewInfo(current.artifact) : null;
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => {
    const controller = new AbortController(); let active = true, objectUrl = '';
    setState({ id: artifactId, artifact: null, url: '', error: '', loading: true }); setDownloading(false);setZoom(1);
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
  useEffect(()=>{
    const element=imageViewport.current;
    if(!element||!current.url)return;
    const zoomImage=(event:WheelEvent)=>{
      if(!event.deltaY)return;
      event.preventDefault();
      setZoom(previous=>Math.max(1,Math.min(3,previous+(event.deltaY<0?.25:-.25))));
    };
    element.addEventListener('wheel',zoomImage,{passive:false});
    return ()=>element.removeEventListener('wheel',zoomImage);
  },[current.url]);
  async function downloadAsset(name?:string) {
    if (downloading || !current.artifact) return;
    const requestedId = artifactId; setDownloading(true);
    try {
      const path='/v1/artifacts/'+requestedId;
      await download(name?path+'/assets/'+name:path,name||'GIS地图.json');
    }
    catch (error: any) { if (alive.current && currentId.current === requestedId) setState(prior => ({ ...prior, error: error.message || '地图下载失败' })); }
    finally { if (alive.current && currentId.current === requestedId) setDownloading(false); }
  }
  return <section ref={floatingRef} className="gs-tool gs-map-preview" role={docked?'region':'dialog'} data-workspace-panel={docked||undefined} aria-label="地图产物预览" style={docked?undefined:{ left: position.x, top: position.y }}>
    <header {...headerProps}><span>地图产物预览</span>{!docked&&<button onClick={onClose} aria-label="关闭地图预览">×</button>}</header>
    {info && <div className="gs-map-preview-info"><strong>{info.title}</strong><dl><dt>输出格式</dt><dd>{info.format.toUpperCase()}</dd><dt>所属工程</dt><dd>{info.project}</dd><dt>地图投影</dt><dd>{info.projection}</dd></dl></div>}
    {Array.isArray(current.artifact?.metadata?.layout_qa)&&<details className="gs-map-preview-info">
      <summary>制图预检 · {current.artifact.metadata.layout_qa.length ? current.artifact.metadata.layout_qa.length+' 项待核查' : '已通过程序版面检查'}</summary>
      <p className="gs-map-help">仅为自动检查，不代替人工目检、数据质量或地图合规审查。</p>
      {current.artifact.metadata.layout_qa.map((issue:any,i:number)=><p className="gs-map-help" key={i}>{({tick_thinned:'按图幅减少了过密的经纬度标注',page_text_clipped:'页眉或页脚越界',page_text_overlap:'页眉或页脚文字重叠',page_text_map_overlap:'页眉页脚与图框重叠',missing_human_source:'建议补充资料来源、作者与日期',print_dpi_below_300:'印刷图分辨率不足 300 DPI',small_print_text:'印刷文字可能过小',feature_labels_omitted:'为避免重叠或越界已隐藏部分标注',check_normalization:'确认分级设色是否需要按面积、人口等归一化',missing_thematic_legend:'缺少专题图例',projected_grid_labels:'当前投影范围不适合边框经纬度标记，保留投影坐标刻度',decoration_outside_frame:'指北针或比例尺超出图框',decoration_overlap:'指北针、比例尺或图例重叠',decoration_on_data:'数据覆盖范围较满，装饰元素可能遮挡有效像元，请目检或调整位置'} as Record<string,string>)[issue.code]||issue.code}{issue.count?'（'+issue.count+' 项）':''}</p>)}
      {current.artifact.downloads?.['recipe.json']&&<button disabled={downloading} onClick={()=>void downloadAsset('recipe.json')}>下载制图参数与验收 JSON</button>}
    </details>}
    <div ref={imageViewport} className="gs-map-preview-image" data-fit={zoom===1?"true":"false"}>{current.loading && <p className="gs-muted" role="status">正在读取地图预览…</p>}{current.url && <img src={current.url} style={{width:zoom>1?`${zoom*100}%`:undefined,maxWidth:zoom>1?'none':undefined,maxHeight:zoom>1?'none':undefined}} alt={(info?.title || 'GIS 地图') + ' · 产物预览'} title={info?.title || 'GIS 地图'} onError={() => { if (currentId.current === artifactId) setState(prior => ({ ...prior, error: '地图预览图像无法显示，可下载主文件查看' })); }} />}</div>
    {current.error && <p className="gs-error" role="alert">{current.error}</p>}
    <footer>
      <div className="gs-preview-zoom" role="group" aria-label="地图预览缩放">
        <button aria-label="缩小地图预览" disabled={!current.url||zoom<=1} onClick={()=>setZoom(zoom-.25)}>−</button>
        <button aria-label="还原地图预览缩放" disabled={!current.url} onClick={()=>setZoom(1)}>{Math.round(zoom*100)}%</button>
        <button aria-label="放大地图预览" disabled={!current.url||zoom>=3} onClick={()=>setZoom(zoom+.25)}>＋</button>
      </div>
      <div className="gs-preview-downloads">
        {Object.keys(current.artifact?.downloads||{}).filter(name=>/^map\.(png|pdf|svg|jpe?g|tiff)$/.test(name)).map(name=>
          <button key={name} disabled={downloading} onClick={()=>void downloadAsset(name)}>{name.split('.').at(-1)?.toUpperCase()}</button>)}
        <button className="gs-primary" disabled={!current.artifact || downloading} onClick={()=>void downloadAsset()}>{downloading ? '正在下载…' : '下载主格式'}</button>
      </div>
    </footer>
  </section>;
}
