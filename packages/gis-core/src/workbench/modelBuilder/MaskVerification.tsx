import React,{useEffect,useId,useRef,useState} from 'react';
import type {LayerRecord,MaskSignature,ModelRun,ProjectRecord,ReferenceOutput} from '../../contracts.generated.ts';
import {api,type Content} from '../api.ts';
import {gridLabels, maskColors, maskLabels, maskReport} from './maskReport.mjs';

type Output={node_id:string;name:string;layer_id?:string;artifact_id?:string};
type Result={
  source:'layer'|'package'; run_id:string; node_id:string;
  status:'equal'|'grid_mismatch'|'mask_mismatch'|'no_common_valid'|'summary_only'|'no_reference';
  exact_match:boolean|null; definition_matches?:boolean;
  candidate:MaskSignature; reference?:MaskSignature; summary?:Partial<ReferenceOutput>;
  grid_checks?:{crs:boolean;dimensions:boolean;affine:boolean;pixel_interpretation:boolean};
  validity_match?:boolean;foreground_match?:boolean;
  common_valid?:number;validity_diff?:number;label_diff_on_common_valid?:number;
  reference_only?:number;candidate_only?:number;
  foreground_intersection?:number;foreground_union?:number;foreground_iou_common_valid?:number|null;
  difference_png?:string;difference_tiff?:string;
};
const count=(n?:number|null)=>n==null?'—':n.toLocaleString('zh-CN');
const keyOf=(layer:LayerRecord)=>JSON.stringify([layer.id,layer.resource.kind,layer.resource.id,layer.resource.version]);
const nameOf=(result:Result)=>'GeoSpace-'+result.run_id.slice(0,8)+'-'+result.node_id;
function saveReport(report:Result,html?:string){
  const {difference_png,difference_tiff,...data}=report;
  const link=document.createElement('a');
  const url=URL.createObjectURL(new Blob([html??JSON.stringify(data,null,2)],{type:html?'text/html;charset=utf-8':'application/json'}));
  link.href=url;link.download=nameOf(report)+(html?'.html':'.json');link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}

export function VerificationResult({result:r,referenceName='原研究包',outputName}:{result:Result;referenceName?:string;outputName?:string}){
  const [exportError,setExportError]=useState('');
  function downloadBrief(){
    try{
      setExportError('');
      saveReport(r,maskReport([{result:r,referenceName,outputName:outputName||r.node_id}]));
    }catch(e){setExportError(e instanceof Error?e.message:'无法导出核验报告。');}
  }
  const a=r.reference,b=r.candidate,g=r.grid_checks;
  const cols=g?Object.entries(g).filter(([,ok])=>!ok).map(([k])=>gridLabels[k as keyof typeof gridLabels]):[];
  const comparable=r.status!=='no_common_valid'&&r.common_valid!=null;
  const verified=r.exact_match&&r.definition_matches!==false;
  const grid=(s?:MaskSignature)=>s?s.width+' × '+s.height:'—';
  const iou=r.foreground_iou_common_valid;
  return <>
    <div className={'gs-verdict '+(verified?'match':'attention')} role="status">
      <strong>{maskLabels[r.status]}</strong>
      {r.definition_matches===false&&<p>模型参数、连线、工具版本或输入已变化。这里仅比较输出与原包的空间分布。</p>}
      {cols.length>0&&<p>{cols.join('、')}不一致。未重采样，请先核对数据源与网格。</p>}
      {(r.status==='summary_only'||r.status==='no_reference')&&<p>可以在地图中导入参考二值 GeoTIFF，再选择该图层做逐像元核验。</p>}
    </div>
    <div className={'gs-verify-body'+(r.difference_png?' with-image':'')}>
      <div>
        <table aria-label="掩膜核验统计">
          <thead><tr><th>指标</th><th>参考</th><th>本次运行</th></tr></thead>
          <tbody>
            <tr><th>有效像元</th><td>{count(a?.valid_count??r.summary?.band1_valid_count)}</td><td>{count(b.valid_count)}</td></tr>
            <tr><th>目标像元</th><td>{count(a?.selected_count??r.summary?.selected_count)}</td><td>{count(b.selected_count)}</td></tr>
            <tr><th>列 × 行</th><td>{grid(a)}</td><td>{grid(b)}</td></tr>
            <tr><th>坐标系</th><td>{a?.crs||'—'}</td><td>{b.crs}</td></tr>
          </tbody>
        </table>
        {r.source==='package'&&a&&g&&!cols.length&&<dl>
          <dt>有效区位置</dt><dd>{r.validity_match?'一致':'不同'}</dd>
          <dt>目标像元位置</dt><dd>{r.foreground_match?'一致':'不同'}</dd>
          <dt>模型与输入</dt><dd>{r.definition_matches?'与导入时一致':'已变化'}</dd>
        </dl>}
        {r.common_valid!=null&&<dl>
          <dt>共同有效像元</dt><dd>{count(r.common_valid)}</dd>
          <dt>有效区差异</dt><dd>{count(r.validity_diff)}</dd>
          {comparable&&<>
            <dt>共同有效区内分类差异</dt><dd>{count(r.label_diff_on_common_valid)}</dd>
            <dt>仅参考 / 仅本次</dt><dd>{count(r.reference_only)} / {count(r.candidate_only)}</dd>
            <dt>目标交集 / 并集</dt><dd>{count(r.foreground_intersection)} / {count(r.foreground_union)}</dd>
            <dt>目标交并比 IoU</dt><dd>{iou==null?'并集为空':iou.toFixed(6)}</dd>
          </>}
        </dl>}
      </div>
      {r.difference_png&&<figure>
        <img src={'data:image/png;base64,'+r.difference_png} alt="掩膜差异图，按原栅格行列显示"/>
        <figcaption>{maskColors.map(([color,text])=><span key={color}><i style={{backgroundColor:color}}/>{text}</span>)}</figcaption>
        <small>透明区域为两图均无数据的像元。</small>
      </figure>}
    </div>
    <details open={r.status==='grid_mismatch'}>
      <summary>网格参数与 SHA-256 摘要</summary>
      {[a,b].map((s,i)=>s&&<section key={i}>
        <strong>{i?'本次运行':'参考'}</strong> · {s.pixel_interpretation==='Area'?'像元区域':'像元中心点'}
        <p>仿射变换 [{s.transform.join(', ')}]</p>
        <p>有效区 <code>{s.validity_sha256}</code></p>
        <p>目标区 <code>{s.foreground_sha256}</code></p>
      </section>)}
    </details>
    <small>{r.source==='package'?'研究包只保存参考摘要。':'交并比仅统计共同有效区内的目标像元。'}核验反映结果一致性，分类精度需用独立真值评估。</small>
    {exportError&&<p role="alert">{exportError}</p>}
    <footer>
      {r.difference_png&&<a download={nameOf(r)+'.png'} href={'data:image/png;base64,'+r.difference_png}>差异图 PNG</a>}
      {r.difference_tiff&&<a download={nameOf(r)+'.tif'} href={'data:image/tiff;base64,'+r.difference_tiff}>差异栅格 GeoTIFF</a>}
      <button type="button" onClick={()=>saveReport(r)}>下载核验报告 JSON</button>
      <button type="button" onClick={downloadBrief} title="包含参考和输出的名称、统计、摘要及可用的差异图">离线报告 HTML</button>
    </footer>
  </>;
}

function RequestResult({projectId,runId,nodeId,outputName,layer}:{projectId:string;runId:string;nodeId:string;outputName:string;layer?:LayerRecord}){
  const [result,setResult]=useState<Result>();
  const [error,setError]=useState('');
  const [attempt,retry]=useState(0);
  const request=JSON.stringify({node_id:nodeId,...(layer?{reference_layer_id:layer.id,expected_resource:layer.resource,include_difference_tiff:true}:{})});
  useEffect(()=>{
    const controller=new AbortController();
    setError('');setResult(undefined);
    api<Result>('POST','/v1/projects/'+projectId+'/model-runs/'+runId+'/verify',JSON.parse(request),controller.signal)
      .then(data=>{if(!controller.signal.aborted)setResult(data);})
      .catch(e=>{if(!controller.signal.aborted)setError(e.message);});
    return ()=>controller.abort();
  },[projectId,runId,request,attempt]);
  if(error)return <p className="gs-model-error" role="alert">{error} <button onClick={()=>retry(n=>n+1)}>重试</button></p>;
  return result?<VerificationResult result={result} referenceName={layer?.name} outputName={outputName}/>:<p role="status">正在核对网格与像元分布…</p>;
}

export function MaskVerification({project,contents,run}:{project:ProjectRecord;contents:Record<string,Content>;run:ModelRun}){
  const dialog=useRef<HTMLDialogElement>(null);
  const title=useId();
  const [open,setOpen]=useState(false);
  const [selected,setSelected]=useState('');
  const [source,setSource]=useState('');
  useEffect(()=>{
    if(!open)return;
    const element=dialog.current;
    element?.showModal();
    return ()=>element?.close();
  },[open]);
  const outputs=run.outputs.filter(o=>o.kind==='raster') as Output[];
  if(run.status!=='succeeded'||!outputs.length)return null;
  const output=outputs.find(o=>o.node_id===selected)||outputs[0];
  const layers=project.layers.filter(l=>l.id!==output.layer_id&&l.resource.id!==output.artifact_id&&
    contents[l.id]?.kind==='raster'&&contents[l.id]?.descriptor?.count===1);
  const layer=layers.find(l=>keyOf(l)===source);
  const archived=run.research_reference?.outputs.find(o=>o.node_id===output.node_id);
  return <>
    <button type="button" onClick={()=>setOpen(true)} title="比较运行时的二值掩膜与研究包或工程图层">核验掩膜</button>
    {open&&<dialog ref={dialog} className="gs-mask-verify" aria-labelledby={title}
      onCancel={e=>{e.preventDefault();setOpen(false);}}>
      <div className="gs-verify-top">
        <h2 id={title}>二值掩膜核验</h2>
        <button type="button" onClick={()=>setOpen(false)} aria-label="关闭掩膜核验">关闭</button>
      </div>
      <p>{run.graph.name} · 修订 {run.revision} · {new Date(run.created_at).toLocaleString('zh-CN')}</p>
      <div className="gs-verify-fields">
        <label>运行成果
          <select value={output.node_id} onChange={e=>{setSelected(e.target.value);setSource('');}}>
            {outputs.map(o=><option key={o.node_id} value={o.node_id}>{o.name}</option>)}
          </select>
        </label>
        <label>参考数据
          <select value={source} onChange={e=>setSource(e.target.value)}>
            <option value="">{archived?.mask_signature?'原研究包 · 空间摘要':archived?'原研究包 · 统计摘要':'选择单波段参考图层…'}</option>
            {source&&!layer&&<option value={source} disabled>参考图层已变化</option>}
            {layers.map(l=><option key={l.id} value={keyOf(l)}>{l.name} · {l.resource.version.slice(-8)}</option>)}
          </select>
        </label>
      </div>
      {source&&!layer?<p role="alert">参考图层已删除或数据版本发生变化，请重新选择。</p>:
        !source&&!archived?<p>请在地图中导入另一份与成果同网格的 0/1 掩膜，再从参考数据中选择它。核验使用运行时的原始成果，保留 NoData。</p>:
        <RequestResult key={JSON.stringify([run.id,output.node_id,source])} outputName={output.name} projectId={project.id} runId={run.id} nodeId={output.node_id} layer={layer}/>}
    </dialog>}
  </>;
}
