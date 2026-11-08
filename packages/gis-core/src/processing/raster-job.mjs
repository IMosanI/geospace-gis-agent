import {rasterContract as contract} from './contract.mjs';
export function rasterParameterError(tool,input,descriptor){
  if(tool.id==='raster.index'&&input.band_a!==undefined&&input.band_a===input.band_b)return 'band_b：第一波段与第二波段必须不同';
  const indices=tool.id==='raster.index'?[input.band_a,input.band_b]:[input.band];
  if(descriptor&&indices.some(i=>i!==undefined&&i>descriptor.count))return 'band：波段编号超过来源影像的实际波段数';
  if(tool.id==='insar.normalize'&&input.quantity&&input.unit&&(input.quantity==='velocity')!==input.unit.endsWith('/year'))return 'unit：形变速率需要每年单位，累计形变需要长度单位';
  return '';
}
export function browserRasterSourceError(descriptor){
  if(!descriptor)return '请等待完整栅格元数据加载';
  if(descriptor.width*descriptor.height>contract.limits.pixels||Math.max(descriptor.width,descriptor.height)>contract.limits.dimension)return '浏览器分析最多262,144像元，请先裁剪或选择 GIS 服务';
  const t=descriptor.transform;
  if(!/^EPSG:\d+$/.test(descriptor.crs)||!t||t[0]<=0||t[4]>=0||t[1]!==0||t[3]!==0)return '浏览器栅格需已识别 EPSG 的标准北向网格，请选择 GIS 服务';
  return '';
}
export function prepareRasterJob(tool,input,project,contents,name,key){
  if(contract.tools[tool.id]!==tool.version)throw new Error('浏览器不支持此栅格工具版本');
  const layer=project.layers.find(l=>l.resource.kind===input.source?.kind&&l.resource.id===input.source?.id);
  if(!layer||contents[layer.id]?.kind!=='raster')throw new Error('请选择已加载的栅格图层');
  const error=rasterParameterError(tool,input,contents[layer.id].descriptor)||browserRasterSourceError(contents[layer.id].descriptor);if(error)throw new Error(error);
  return {project_id:project.id,publication:{request:{request_key:key,tool_id:tool.id,implementation_id:contract.id,input:structuredClone(input),output_name:name.trim()},tool_version:tool.version,engine_version:contract.version,sources:{source:{layer_id:layer.id,resource:structuredClone(layer.resource)}}}};
}
export function createRasterSnapshotLoader(fetchSnapshot){
  let cached;
  return async(job,signal)=>{
    signal?.throwIfAborted();
    const p=job.publication,key=JSON.stringify([job.project_id,p.engine_version,p.tool_version,p.request.tool_id,p.request.input,p.sources]);
    if(cached?.key===key)return cached.snapshot;
    const snapshot=await fetchSnapshot(job.project_id,p,signal);signal?.throwIfAborted();
    if(snapshot?.tool_id!==p.request.tool_id||snapshot.tool_version!==p.tool_version||snapshot.engine_version!==p.engine_version||snapshot.source?.layer_id!==p.sources.source.layer_id||['kind','id','version'].some(k=>snapshot.source?.resource?.[k]!==p.sources.source.resource[k]))throw new Error('像元快照来源或版本与当前图层不一致');
    cached={key,snapshot};return snapshot;
  };
}
export function toBase64(bytes){
  let raw='';for(let start=0;start<bytes.length;start+=32768)raw+=String.fromCharCode(...bytes.subarray(start,start+32768));return btoa(raw);
}
export function downloadRasterResult(result,name){
  const url=URL.createObjectURL(new Blob([result.tiff],{type:'image/tiff'})),link=document.createElement('a');link.href=url;link.download=(name.trim()||'栅格成果').replace(/[<>:"/\\|?*\x00-\x1f]/g,'_').replace(/\.(tiff?|geojson|json)$/i,'')+'.tif';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
