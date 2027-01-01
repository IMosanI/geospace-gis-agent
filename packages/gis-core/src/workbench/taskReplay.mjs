// Only simple layer-based tools can be safely reopened in the standard form.
// Never serialize a historical request directly (prompt, context, retry key, etc.).
const fields = new Map(Object.entries({
  'vector.buffer':['distance','unit','dissolve'],
  'vector.centroid':[], 'vector.dissolve':[],
  'raster.index':['index','band_a','band_b','negative_reflectance'],
  'raster.ndvi':['red_band','nir_band','quality_band','quality_values','red_scale','red_offset','nir_scale','nir_offset'],
  'raster.clip':['band','bbox'], 'raster.stats':['band'],
  'raster.threshold':['band','minimum','maximum'],
  'raster.otsu':['band','bins','direction','value_min','value_max']
}));
const id = value => typeof value==='string' && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}$/.test(value);
const safeValue = v => Number.isFinite(v) || typeof v==='boolean' ||
  (typeof v==='string' && /^[a-zA-Z0-9_-]{1,48}$/.test(v)) ||
  (Array.isArray(v) && v.every(Number.isFinite));

export function recipeInput(toolId, input) {
  const allowed=fields.get(toolId), source=input?.source;
  if(!allowed || !['dataset','artifact','raster'].includes(source?.kind) || !id(source.id))return null;
  const result={source:{kind:source.kind,id:source.id}};
  for(const [key,value] of Object.entries(input)){
    if(key==='source'||value==null)continue;
    if(!allowed.includes(key)||!safeValue(value))return null;
    result[key]=value;
  }
  return result;
}

export function canReplay(task){
  return ['succeeded','failed','cancelled'].includes(task.status) &&
    Boolean(recipeInput(task.request.tool_id,task.request.input)) &&
    (!task.request.implementation_id || ['python','browser-raster','browser-jsts','browser-wasm'].includes(task.request.implementation_id));
}

export function replayValues(task,tool,layers){
  const input=recipeInput(tool.id,task.request.input);
  if(!input || task.request.tool_id!==tool.id)throw new Error('无法读取原始分析参数');
  const ref=task.source_snapshot;
  const match=ref && input.source.kind===ref.kind && input.source.id===ref.id &&
    layers.find(l=>l.resource.kind===ref.kind && l.resource.id===ref.id && l.resource.version===ref.version);
  const warning=!ref?'原任务没有输入版本记录':!match?'原输入已移除或版本已变化':
    task.tool_version!==tool.version?'工具版本已变化或缺少版本记录':'';
  if(warning)delete input.source;
  return {input,warning};
}

export function recipes(project_id,tool_id,values,publish_layer){
  const input=recipeInput(tool_id,values);
  if(!input||!id(project_id))return null;
  const args={project_id,tool_id,input,publish_layer,use_cache:false,implementation_id:'python'};
  return {
    CLI:"geospace run "+project_id+" "+tool_id+" --impl python --no-cache "+
      (publish_layer?'':'--no-publish ')+"--input '"+JSON.stringify(input)+"'",
    MCP:JSON.stringify({name:'gis_run',arguments:args},null,2)
  };
}
