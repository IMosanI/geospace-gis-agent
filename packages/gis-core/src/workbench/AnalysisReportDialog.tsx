import {useDockedPanel} from './WorkspaceViews.tsx';
import React,{useEffect,useRef,useState} from 'react';
import {api,download,type Task} from './api.ts';
import {otsuBrief} from './offlineBrief.mjs';
import {AnalysisReportChart} from './AnalysisReportChart.tsx';
import {useFloatingWindow} from './useFloatingWindow.tsx';
const names:Record<string,string>={class:'等级',lower:'下界',upper:'上界（含）',area_km2:'面积（km²）',shortboard_count:'主导短板数',grids:'治理单元数',valid_km2:'有效面积（km²）',group:'分组值',feature_count:'相交要素对数',count:'有效值数',sum:'总和',mean:'均值',min:'最小值',max:'最大值',std:'总体标准差',source_index:'输入序号（从 0 开始）',source_id:'输入 ID',near_index:'近邻序号（从 0 开始）',near_id:'近邻 ID',distance_m:'距离（米）',near_rank:'近邻排名',from_x:'输入经度',from_y:'输入纬度',near_x:'近邻经度',near_y:'近邻纬度',near_angle:'方向角（度）',neighbor_index:'邻接序号（从 0 开始）',neighbor_id:'邻接 ID',length_m:'共享边长（米）',node_count:'边界交点数',area_m2:'面积（平方米）',zone_value:'分区值',class_value:'类别值',percentage:'占比（%）',point_count:'点数',apportioned_sum:'比例分摊合计',category:'类别编码',label:'类别名称',pixel_count:'像元数',share_pct:'占比（%）',code:'变化编码',from_class:'前期类别',to_class:'后期类别',metric:'统计指标',value:'数值'};
Object.assign(names,{
  origin:'起点序号',destination:'终点序号',reachable:'可达',status:'状态',origin_snap_m:'起点吸附距离（米）',destination_snap_m:'终点吸附距离（米）',minutes:'行程（分钟）',covered:'时限内可达',
  samples:'样本数',excluded:'排除空值数',moran_i:'全局 Moran I',expected_i:'期望值',p_value:'置换 p 值',neighbors:'近邻数',permutations:'置换次数',seed:'随机种子',
  operation:'分析方法',valid_count:'有效像元数',filled_cells:'填洼像元数',threshold:'河网阈值',outlet:'出口行列',upstream_cells:'上游像元数',bands:'波段数',outside:'范围外点数',first_band_missing:'首波段空值数',loocv_rmse:'留一均方根误差',loocv_mae:'留一平均绝对误差'
});
const statusNames:Record<string,string>={reachable:'可达',outside_snap:'超出吸附距离',disconnected:'路网不连通'};
const pctColumns=new Set(['share_pct','percentage','change_rate_pct']);
function formatCell(column:string,item:any){
  if(item===null||item===undefined)return '—';
  if(typeof item==='boolean')return item?'是':'否';
  if(column==='status'&&Object.hasOwn(statusNames,item))return statusNames[item];
  if(typeof item==='object')return JSON.stringify(item);
  if(typeof item==='number'&&Number.isFinite(item)){
    if(pctColumns.has(column))return item.toFixed(2);
    if(Number.isInteger(item))return String(item);
    return String(Number(item.toFixed(4)));
  }
  return String(item);
}
function rasterSummaryFallback(artifact:any){
  const meta=artifact?.metadata;
  if(!meta||typeof meta!=='object')return null;
  const labels:Array<[string,string]>=[['valid_count','有效像元数'],['invalid_count','无效像元数'],['selected_count','目标像元数'],['minimum','最小值'],['maximum','最大值'],['mean','均值'],['standard_deviation','标准差'],['area_m2','面积（平方米）'],['area_km2','面积（km²）']];
  const rows=labels.filter(([k])=>typeof meta[k]==='number'&&Number.isFinite(meta[k])).map(([k,label])=>({metric:label,value:meta[k]}));
  if(!rows.length)return null;
  return {columns:['metric','value'],rows,metadata:{notes:meta.statistics||'栅格全分辨率统计摘要。'}};
}
export function AnalysisReportDialog({artifactId,onClose,task,canPackage,onStudio}:{onStudio?:(table:import('./figureSpec.ts').Table,title:string)=>void;canPackage?:boolean;artifactId:string;onClose:()=>void;task?:Task}){
 const docked=useDockedPanel();
  const element=useRef<HTMLElement>(null),header=useFloatingWindow(element);
  const [scope,setScope]=useState(''),[date,setDate]=useState('');
  const [exporting,setExporting]=useState(false),[exportError,setExportError]=useState('');
  const [artifact,setArtifact]=useState<any>(null),[error,setError]=useState(''),[view,setView]=useState<'table'|'chart'>('table');
  const downloadJob=useRef<AbortController|null>(null);
  useEffect(()=>()=>downloadJob.current?.abort(),[artifactId]);
  async function saveBrief(){
    if(exporting)return;
    const controller=new AbortController();downloadJob.current=controller;
    setExporting(true);setExportError('');
    try {
      const image=await api('GET','/v1/rasters/'+encodeURIComponent(artifact.raster.id)+'/preview.png?band=1',undefined,controller.signal);
      if(controller.signal.aborted)return;
      const html=otsuBrief(artifact,task,image.data,scope,date);
      const url=URL.createObjectURL(new Blob([html],{type:'text/html;charset=utf-8'}));
      const a=document.createElement('a');
      a.href=url;a.download='GeoSpace-Otsu-'+artifactId.slice(0,8)+'.html';a.click();
      setTimeout(()=>URL.revokeObjectURL(url),30000);
    } catch(e:any) {
      if(!controller.signal.aborted)setExportError(e.message);
    } finally {
      if(!controller.signal.aborted)setExporting(false);
    }
  }
  useEffect(()=>{setScope('');setDate('');setExportError('');setExporting(false);setArtifact(null);setError('');setView('table');const abort=new AbortController();api('GET','/v1/artifacts/'+artifactId,undefined,abort.signal).then(setArtifact).catch(e=>{if(!abort.signal.aborted)setError(e.message);});return()=>abort.abort();},[artifactId]);
  const [preview,setPreview]=useState('');
  useEffect(()=>{
    setPreview('');
    const abort=new AbortController(),url=artifact?.preview?.url;
    if(artifact?.type==='RasterResult'&&typeof url==='string'){
      api('GET',url,undefined,abort.signal).then(r=>{if(!abort.signal.aborted&&r.data)setPreview('data:image/png;base64,'+r.data);}).catch(()=>{});
    }
    return ()=>abort.abort();
  },[artifact]);
  const features=artifact?.type==='FeatureCollection'?artifact.features:artifact?.type==='Feature'?[artifact]:null;
  const sample=features?.slice(0,200).map((f:any)=>({'几何类型':f.geometry?.type,...(f.id!=null?{'要素 ID':f.id}:{}),...f.properties}));
  const table=sample&&!artifact?.metadata?.report?{rows:sample,columns:Array.from(new Set(sample.flatMap((r:any)=>Object.keys(r)))).slice(0,32),
    metadata:{notes:features.length?'共 '+features.length+' 个要素，预览前 200 行、32 列。':'0 个要素，请检查筛选条件。'}}:null;
  const report=artifact?.metadata?.report || table || (artifact?.type==='RasterResult' ? rasterSummaryFallback(artifact) : null) || artifact;
  const dataset=artifact?.type==='DatasetSummary'&&artifact?.dataset;
  const overview=dataset&&typeof dataset==='object'?[
    ['数据集',typeof dataset.name==='string'?dataset.name:null],['要素数',Number.isSafeInteger(dataset.feature_count)?dataset.feature_count:null],
    ['几何类型',Array.isArray(dataset.geometry_types)?dataset.geometry_types.filter((v:any)=>typeof v==='string').join('、'):null],
    ['字段数',Array.isArray(dataset.fields)?dataset.fields.length:null],['文件大小',Number.isSafeInteger(dataset.byte_size)?dataset.byte_size.toLocaleString('zh-CN')+' 字节':null],
    ['数据范围',Array.isArray(dataset.bbox)&&dataset.bbox.length===4&&dataset.bbox.every(Number.isFinite)?dataset.bbox.join(', '):null],
  ].filter(([,value])=>value!==null&&value!==''):null;
  const notes=report?.metadata?.notes || (artifact?.metadata?.operation==='frequency'?'空值单独计为一组。':artifact?.metadata?.operation==='summary'?'忽略统计字段中的空值，总体标准差采用除以 N 的定义。':'');
  const columnName=(column:string)=>column==='feature_count'&&artifact?.metadata?.operation!=='tabulate_intersection'?'要素数':
    column==='length_m'&&artifact?.metadata?.operation==='tabulate_intersection'?'相交长度（米）':names[column]||column;
  const input = task?.request.input;
  const measure = task?.request.tool_id==='vector.summary' && input && typeof input==='object' && 'field' in input && typeof input.field==='string' ? input.field : '';
  const chartColumnName=(column:string)=>{
    const label=columnName(column);
    return measure&&['sum','mean','min','max','std'].includes(column) ? label+'（'+measure+'）' : label;
  };
  return <section ref={element} className="gs-tool gs-analysis-report" role={docked?'region':'dialog'} data-workspace-panel={docked||undefined} aria-label="统计分析报告" style={docked?undefined:{left:80,top:90,width:680,height:520}}>
    <header {...header}><span>{table?'矢量成果预览':'统计分析报告'}</span>{!docked&&<button onClick={onClose} aria-label="关闭统计报告">×</button>}</header>
    {error?<p className="gs-error" role="alert">{error}</p>:!artifact?<p>正在读取报告…</p>:<div className="gs-tool-fields">
      {preview&&<figure><img style={{maxWidth:'100%',maxHeight:260,objectFit:'contain'}} src={preview} alt="栅格成果只读预览"/><figcaption>{artifact.raster.name} · {artifact.raster.width} × {artifact.raster.height} · 预览不改变地图</figcaption></figure>}
      {artifact.metadata?.area_label&&<p role="note">面积口径 · {artifact.metadata.area_label}</p>}
      {artifact.metadata?.operation==='otsu' && artifact.raster?.role==='mask' &&
        <details className="gs-offline-brief">
          <summary>导出离线图文简报</summary>
          <label>研究范围（可选）<input maxLength={80} placeholder="例如 鄱阳湖北部局部样区" value={scope} onChange={e=>setScope(e.target.value)}/></label>
          <label>影像日期（可选）<input type="date" value={date} onChange={e=>setDate(e.target.value)}/></label>
          <p>文件含分类图、地理范围、阈值和统计结果。请核对日期和范围后再分享。</p>
          <button type="button" disabled={exporting} onClick={saveBrief}>{exporting?'正在生成…':'下载离线 HTML'}</button>
          {canPackage && task && <p>
            <a download="MNDWI-Otsu.research.geospace.zip" href={'/api/geospace/project-package?project_id='+encodeURIComponent(task.project_id)+'&format=research&task_id='+encodeURIComponent(task.id)}>下载水体研究复算包</a>
            <br/>含完整输入 TIFF（可能带有原始元数据）和可编辑模型。导入后请到地理建模检查并运行。仅适用于本工程的 MNDWI → Otsu。
          </p>}
          {exportError && <p role="alert">{exportError}</p>}
        </details>}
      {Array.isArray(artifact.warnings) && artifact.warnings.map((warning:string)=><p role="alert" key={warning}>{warning}</p>)}
      {!Array.isArray(report?.rows)?<div className="gs-report-overview">{overview?.length?<><h3>数据集概况</h3><dl>{overview.map(([name,value])=><React.Fragment key={name}><dt>{name}</dt><dd>{value}</dd></React.Fragment>)}</dl><p className="gs-muted">这是已登记数据的描述，不是分组统计表。</p></>:<p className="gs-muted">这项成果不含统计表，可下载完整报告查看。</p>}</div>:<><p>{report.rows?.length??0} 行结果{notes?' · '+notes:''}</p><div className="gs-report-views" role="group" aria-label="报告视图">
      <button aria-pressed={view==='table'} onClick={()=>setView('table')}>数据表</button>
       {!table&&onStudio&&Array.isArray(report.columns)&&report.rows.length>0&&<button onClick={()=>onStudio(report,task?.request.output_name||'')}>学术制图工作室</button>}
      {!table&&<button aria-pressed={view==='chart'} onClick={()=>setView('chart')}>图表</button>}
    </div>{view==='chart'?<AnalysisReportChart columns={report.columns??[]} rows={report.rows??[]} columnName={chartColumnName} reportTitle={task?.request.output_name||undefined}/>:<><div className="gs-db-result"><table><thead><tr>{report.columns?.map((column:string)=><th key={column}>{columnName(column)}</th>)}</tr></thead><tbody>{report.rows?.slice(0,200).map((row:any,index:number)=><tr key={index}>{report.columns.map((column:string)=><td key={column}>{formatCell(column,row[column])}</td>)}</tr>)}</tbody></table></div>{report.rows?.length>200&&<p className="gs-muted">窗口显示前 200 行，下载报告包含全部结果。</p>}</>}</>}</div>}
    <footer><span>报告保存在当前工程的任务记录中</span><button disabled={!artifact} onClick={()=>download('/v1/artifacts/'+artifactId,table?'矢量成果.geojson':'统计报告.json').catch(e=>setError(e.message))}>{table?'下载 GeoJSON':'下载报告'}</button></footer>
  </section>;
}
