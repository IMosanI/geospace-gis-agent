// Only the explicit “显示并定位” action may change visibility.
export function sameCamera(view,center,zoom,camera){
 return !!view && Math.abs(view.zoom-zoom)<1e-5 && center.every((v,i)=>Math.abs(v-view.center[i])<1e-6)
  && (!camera || (Math.abs((view.bearing||0)-camera.bearing)<1e-5 && Math.abs((view.pitch||0)-camera.pitch)<1e-5));
}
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
 if(!layer.visible){
  project=await api('PATCH',root+'/layers/'+layerId,{revision:project.revision,visible:true});check();
 }
 return {project,content,empty:false,transparent:layer.style.opacity===0};
}
