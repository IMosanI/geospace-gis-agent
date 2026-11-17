import {formKind,resolveInput,toolGeometryTypes} from './toolForm.mjs';
import {toolFormSchema} from './toolCatalog.mjs';
export function captureSelection(project,contents,selection,activeLayerId){
 const groups=[];
 for(const layer of project?.layers||[]){
  const content=contents[layer.id];if(!layer.visible||content?.kind!=='vector')continue;
  const indices=[...new Set(selection.filter(hit=>hit.layerId===layer.id&&hit.version===layer.resource.version&&Number.isInteger(hit.index)&&content.geojson?.features?.[hit.index]).map(hit=>hit.index))].sort((a,b)=>a-b);
  if(indices.length)groups.push({layerId:layer.id,name:layer.name,resource:{...layer.resource},indices,geometryTypes:[...new Set(indices.map(index=>content.geojson.features[index].geometry?.type).filter(Boolean))]});
 }
 return groups.sort((a,b)=>a.layerId===activeLayerId?-1:b.layerId===activeLayerId?1:0);
}
export function selectionInputField(tool,geometryTypes=[]){
 if(!tool.id.startsWith('vector.'))return null;
 const schema=toolFormSchema(tool);
 for(const field of ['source','left','target']){
  const node=resolveInput(schema,schema.properties?.[field]);
  const kinds=node?.properties?.kind?.enum||[node?.properties?.kind?.const];
  if(formKind(field,node||{},tool.id)!=='reference'||!kinds.includes('dataset'))continue;
  const allowed=toolGeometryTypes(tool.id,field,node);
  if(allowed&&geometryTypes.some(type=>!allowed.includes(type)))return null;
  return field;
 }
 return null;
}
