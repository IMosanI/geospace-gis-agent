export function compatibleQgisLayers(node, layers, contents) {
  const allowed = node.allowed_resource_kinds || (node.resource_kind === 'multiple' ? ['vector','raster'] : [node.resource_kind]);
  return layers.filter(layer => {
    const content=contents[layer.id], kind=content?.kind || (layer.resource.kind==='raster' ? 'raster':'vector');
    if (!allowed.includes(kind)) return false;
    const geometry={Point:0,MultiPoint:0,LineString:1,MultiLineString:1,Polygon:2,MultiPolygon:2};
    return kind!=='vector' || !node.data_types?.length || node.data_types.includes(-1) || node.data_types.includes(5) || (content?.descriptor?.geometry_types || []).every(type => node.data_types.includes(geometry[type]));
  });
}
export function qgisPayload(algorithmId, selections, values, output, crs, project) {
  const sources=[], rasters=[], bindings={}; const refs=new Map();
  for (const [name, selected] of Object.entries(selections)) {
    const ids=Array.isArray(selected) ? selected : selected ? [selected] : [];
    if (!ids.length) continue;
    const bound=ids.map(id => {
      const layer=project.layers.find(item=>item.id===id);
      if (!layer) throw new Error(name+'：输入图层已失效');
      const kind=layer.resource.kind==='raster' || layer.__qgisKind==='raster' ? 'raster':'vector';
      const key=kind+':'+layer.resource.kind+':'+layer.resource.id;
      if (!refs.has(key)) {const list=kind==='raster' ? rasters:sources;refs.set(key,kind+':'+list.length);list.push({kind:layer.resource.kind,id:layer.resource.id});}
      return refs.get(key);
    });
    bindings[name]=Array.isArray(selected) ? bound : bound[0];
  }
  if (sources.length>8 || rasters.length>8) throw new Error('每类输入最多 8 个资源');
  return {algorithm_id:algorithmId,sources,rasters,bindings,parameters:Object.fromEntries(Object.entries(values).filter(([,v])=>v!==undefined&&v!==null)),output_parameter:output,...(crs?.trim() ? {calculation_crs:crs.trim()}: {})};
}
export function validateQgisForm(contract, selections, values, output, crs, project, contents) {
  if (!contract?.supported) return '此算法的参数或输出类型尚未接入';
  if (!contract.outputs[output]) return '请选择成果输出';
  if (crs && !new RegExp('^EPSG:[0-9]{4,6}'+String.fromCharCode(36)).test(crs)) return '计算坐标系请填写 EPSG:代码';
  for (const [name,node] of Object.entries(contract.parameters)) {
    if (node.kind==='resource') {
      const selected=selections[name], ids=Array.isArray(selected)?selected:selected?[selected]:[];
      if (!ids.length && !node.optional) return node.label+'：请选择工程图层';
      if (ids.length>8) return node.label+'：最多选择 8 层';
      const allowed=compatibleQgisLayers(node,project.layers,contents);
      if (ids.some(id=>!allowed.some(layer=>layer.id===id))) return node.label+'：图层类型不兼容或已失效';
      continue;
    }
    const value=values[name];
    if (node.kind==='unsupported') {if(value!==undefined&&value!==null) return node.label+'：暂不支持此参数';continue;}
    if (value===undefined||value===null) {if(!node.optional&&node.default==null) return node.label+'：请填写必填值';continue;}
    if (['number','distance','band'].includes(node.kind)) {
      if (typeof value!=='number'||!Number.isFinite(value)||(node.integer||node.kind==='band')&&!Number.isSafeInteger(value)) return node.label+'：请输入有效数值';
      if (Math.abs(value)>1e12||node.minimum!=null&&value<node.minimum||node.maximum!=null&&value>node.maximum||node.kind==='distance'&&Math.abs(value)>100000) return node.label+'：数值超出允许范围';
    }
    if (node.kind==='boolean'&&typeof value!=='boolean') return node.label+'：请选择布尔值';
    if (node.kind==='enum') {
      const selected=node.multiple&&Array.isArray(value)?value:[value];
      if (!selected.length||selected.some(item=>node.static_strings?!node.options.includes(item):!Number.isInteger(item)||item<0||item>=node.options.length)) return node.label+'：请选择合法选项';
    }
    if (node.kind==='crs'&&(typeof value!=='string'||!new RegExp('^EPSG:[0-9]{4,6}'+String.fromCharCode(36)).test(value))) return node.label+'：请填写 EPSG:代码';
    if (node.kind==='field'||node.kind==='band') {
      const parent=project.layers.find(layer=>layer.id===selections[node.parent]),descriptor=parent?contents[parent.id]?.descriptor:null;
      if (!descriptor) return node.label+'：请先选择所属图层';
      if (node.kind==='band'&&(value<1||value>descriptor.count)) return node.label+'：波段不存在';
      if (node.kind==='field') {const selected=Array.isArray(value)?value:[value];if(selected.some(item=>!descriptor.fields?.some(field=>field.name===item))) return node.label+'：字段不存在';}
    }
    if (node.kind==='string'&&(typeof value!=='string'||value.length>300||/^(field|expression):/.test(value))) return node.label+'：请输入普通文本';
    if (node.kind==='extent'&&(!Array.isArray(value)||value.length!==4||value.some(v=>typeof v!=='number'||!Number.isFinite(v)||Math.abs(v)>1e12)||value[0]>=value[2]||value[1]>=value[3]))return node.label+'：请填写目标坐标系中的西、南、东、北，且西 < 东、南 < 北';
  }
  try {qgisPayload('native:fixture',selections,values,output,crs,{...project,layers:project.layers.map(l=>({...l,__qgisKind:contents[l.id]?.kind}))});} catch(e){return e.message;}
  return '';
}
