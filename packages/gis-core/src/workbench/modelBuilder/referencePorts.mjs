export function inputPorts(tool,node){
 return [...(tool?.ports||[]),...(tool?.reference_lists||[]).flatMap(slot=>(Array.isArray(node.parameters?.[slot])?node.parameters[slot]:[]).map((row,index)=>({name:slot+':'+index,kind:tool.reference_list_types?.[slot]||(slot==='rasters'?'raster':'vector'),required:true,label:row?.alias||slot+' '+(index+1)})))];
}
export function clearBinding(parameters,path){
 const next=structuredClone(parameters||{}),[slot,index]=path.split(':');
 if(index===undefined)delete next[slot];
 else if(next[slot]?.[Number(index)]){for(const key of ['id','kind','version','node_id'])delete next[slot][Number(index)][key];}
 return next;
}
