export function cellType(value){return value==null?'null':typeof value==='number'?'number':typeof value==='boolean'?'boolean':typeof value==='object'?'json':'string';}
export function parseCell(type,text){
 if(type==='null')return null;
 if(type==='number'){if(text.trim()===''||!Number.isFinite(Number(text)))throw new Error('请输入有限数值；空值请选 NULL');return Number(text);}
 if(type==='boolean'){if(text!=='true'&&text!=='false')throw new Error('请选择布尔值');return text==='true';}
 if(type==='json')return JSON.parse(text);
 return text;
}
const same=(a,b)=>a?.kind===b?.kind&&a?.id===b?.id&&a?.version===b?.version;
export function retainedSelection(selection,project,contents,transitions,pending=new Map()){
 return selection.flatMap(hit=>{
  const layer=project?.layers.find(item=>item.id===hit.layerId);
  if(!layer?.visible||!contents[hit.layerId]?.geojson?.features?.[hit.index])return [];
  if(!hit.version||hit.version===layer.resource.version)return [hit];
  const transition=transitions.get(hit.layerId);
  if(transition?.versions.includes(hit.version)&&same(transition.after,layer.resource))return [{...hit,version:layer.resource.version}];
  return [...pending.values()].some(item=>item.projectId===project?.id&&item.layerId===hit.layerId&&item.resource.version===hit.version)?[hit]:[];
 });
}
export function recordAttributeTransition(transitions,receipt){
 if(!receipt.preserve_selection||!receipt.previous_resource||!receipt.resource)return;
 const old=transitions.get(receipt.layer_id);
 transitions.set(receipt.layer_id,{versions:[...new Set([...(old&&same(old.after,receipt.previous_resource)?old.versions:[]),receipt.previous_resource.version])].slice(-51),after:receipt.resource});
}
