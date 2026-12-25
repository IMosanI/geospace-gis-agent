// Only registered receipt shapes and project-scoped descriptors can become interactive UI.
const idPattern = /^[A-Za-z0-9-]{1,128}$/;
const actions = new Set(['task','map','report','layer','diagnostic']);
export const states = Object.freeze({queued:'排队中',running:'计算中',cancelling:'正在取消',cancelled:'已取消',succeeded:'已完成',failed:'失败'});
export const kinds = Object.freeze({task:'分析任务',vector:'矢量图层',raster:'栅格成果',report:'统计报告',map:'专题地图',document:'成果文件'});
export const validId = value => typeof value === 'string' && idPattern.test(value);
const rasterReports=new Set(['raster.otsu','raster.jenks','raster.governance_grid','raster.change_matrix','raster.class_majority','raster.stats','raster.ndvi','raster.index']);
export const hasReport = card=>!!card?.artifactId&&(card.kind==='report'||((['raster','vector'].includes(card.kind)&&rasterReports.has(card.toolId))));
const aggregatePreviews=new Set(['raster.otsu','raster.stats','raster.jenks','raster.governance_grid','raster.change_matrix']);
export const canSampleReport=card=>hasReport(card)&&(!!card.tablePreview||aggregatePreviews.has(card.toolId));
export const activeState = status => ['queued','running','cancelling'].includes(status);
export const isTaskTool = name => ['gis_run','gis_task','gis_result'].includes(name);
export function receiptTask(message, projectId) {
  if (!validId(projectId) || message?.role !== 'tool' || message.status !== 'done' || !isTaskTool(message.name)
      || typeof message.result !== 'string' || message.result.length > 2_000_000) return null;
  try {
    const value = JSON.parse(message.result), task = value?.task || value;
    if (!validId(task?.id) || task.project_id !== projectId || !Object.hasOwn(states,task.status)
        || typeof task.request?.tool_id !== 'string') return null;
    return {taskId:task.id,projectId,status:task.status};
  } catch { return null; }
}
const scalar = value => typeof value === 'string' ? value.slice(0,240) : Number.isFinite(value) ? value : null;
export function normalizedCard(raw, projectId) {
  if (!validId(projectId) || !validId(raw?.task_id) || !Object.hasOwn(states,raw.status) || !Object.hasOwn(kinds,raw.kind)) return null;
  const succeeded=raw.status==='succeeded', artifact=succeeded&&validId(raw.artifact_id)?raw.artifact_id:null;
  const base='/v1/projects/'+projectId+'/assistant-results/'+raw.task_id;
  const layer=artifact&&validId(raw.output_layer_id)&&raw.resource?.id===artifact&&raw.resource.kind==='artifact'&&typeof raw.resource.version==='string'&&raw.resource.version.length>0?raw.output_layer_id:null;
  return {projectId,taskId:raw.task_id,toolId:typeof raw.tool_id==='string'?raw.tool_id.slice(0,100):'',name:typeof raw.name==='string'&&raw.name.trim()?raw.name.slice(0,200):'GIS 分析',
    status:raw.status,kind:artifact?raw.kind:'task',artifactId:artifact,layerId:layer,
    resourceVersion:layer?raw.resource.version:null,tablePreview:artifact?reportSample(raw.table_preview):null,previewPath:artifact&&raw.kind==='map'&&raw.preview_path===base+'/preview.png'?raw.preview_path:null,
    metrics:artifact&&Array.isArray(raw.metrics)?raw.metrics.filter(m=>typeof m?.label==='string'&&m.label&&scalar(m.value)!==null).slice(0,8)
      .map(m=>({label:m.label.slice(0,75),value:scalar(m.value),unit:typeof m.unit==='string'?m.unit.slice(0,32):''})):[]};
}
export function deepLink(projectId,taskId,action='task') {
  if (!validId(projectId)||!validId(taskId)||!actions.has(action))return null;
  return '/?'+new URLSearchParams({workspace:'tasks',project:projectId,task:taskId,...(action==='task'?{}:{result:action})});
}
export function readTaskLink(search) {
  const q=new URLSearchParams(search);
  if(!q.has('task'))return null;
  const a=q.get('project'), b=q.get('project_id'), projectId=a||b, taskId=q.get('task'), action=q.get('result')||'task';
  if((q.has('project')&&!a)||(q.has('project_id')&&!b)||(a&&b&&a!==b)||q.getAll('result').length>1||q.getAll('project').length>1||q.getAll('project_id').length>1||q.getAll('task').length>1||
     !validId(projectId)||!validId(taskId)||!actions.has(action))return {error:'任务链接无效，请从原工程重新打开成果。'};
  return {projectId,taskId,action};
}
// A bounded preview, not a new analysis. Only scalar table values are retained;
// bars compare a single numeric column (never aggregate, or compare unlike KPI units).
export function reportSample(artifact) {
  const table=artifact?.metadata?.report||artifact;
  if(!Array.isArray(table?.rows)||!Array.isArray(table.columns))return null;
  const all=table.columns.filter(k=>typeof k==='string'&&k.length>0&&k.length<=96&&!['__proto__','constructor','prototype'].includes(k));
  if(!all.length)return null;
  const columns=[...new Set(all)].slice(0,5);
  const rows=table.rows.slice(0,5).map(row=>Object.fromEntries(columns.map(k=>[k,row&&Object.hasOwn(row,k)?scalar(row[k]):null])));
  const metric=columns.find(k=>['count','feature_count','area_km2','share_pct','mean','point_count','pixel_count','area_m2','percentage'].includes(k)&&rows.some(r=>Number.isFinite(r[k])));
  const category=columns.find(k=>k!==metric&&['group','class','class_value','zone_value','label','category','code'].includes(k));
  const points=metric&&category?rows.filter(row=>row[category]!==null&&Number.isFinite(row[metric])&&row[metric]>=0).map(row=>({label:String(row[category]),value:row[metric]})):[];
  const declared=(value,min)=>Number.isSafeInteger(value)&&value>=min?value:min;
  return {columns,rows,total:declared(table.total_rows,table.rows.length),columnCount:declared(table.total_columns,all.length),metric,points};
}
