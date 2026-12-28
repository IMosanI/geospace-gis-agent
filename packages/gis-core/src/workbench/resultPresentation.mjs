// Explicit result viewing restores visibility and raises the layer without changing its data.
export function emptyVector(content) {
 return content?.kind==='vector' && Array.isArray(content.geojson?.features) && content.geojson.features.length===0;
}
export async function revealResult(api,projectId,layerId,isCurrent=()=>true,expected=null) {
 const root='/v1/projects/'+projectId;
 let project=await api('GET',root);
 const check=()=>{if(!isCurrent())throw new Error('工程已切换，请在原工程查看成果');};check();
 const layer=project.layers.find(layer=>layer.id===layerId);
 if(expected&&(!layer||layer.source_revision||layer.resource?.kind!=='artifact'||layer.resource.id!==expected.id||layer.resource.version!==expected.version))throw new Error('成果图层已变更，未移动地图。请检查原始任务。');
 if(!layer)throw new Error('成果图层已移除，请重新运行分析或导入成果');
 const content=await api('GET',root+'/layers/'+layerId+'/content');check();
 if(emptyVector(content))return {project,content,empty:true};
 if(!layer.visible||layer.style.opacity===0){
  project=await api('PATCH',root+'/layers/'+layerId,{revision:project.revision,visible:true,...(layer.style.opacity===0?{style:{...layer.style,opacity:1}}:{})});check();
 }
 if(project.layers[0]?.id!==layerId){
  project=await api('PATCH',root,{revision:project.revision,layer_order:[layerId,...project.layers.filter(layer=>layer.id!==layerId).map(layer=>layer.id)]});check();
 }
 return {project,content,empty:false};
}
