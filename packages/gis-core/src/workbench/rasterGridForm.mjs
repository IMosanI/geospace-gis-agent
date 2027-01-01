export const rasterMethods = { nearest:'最近邻（类别数据）', bilinear:'双线性', cubic:'三次卷积', average:'面积平均（连续指标）' };
export const rasterFunctions = new Set(['abs','sqrt','log','exp','minimum','maximum','where','clip','sin','cos','and','or','not','True','False']);
const reservedAliases = new Set('False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield'.split(' '));
export function rasterLayers(project, contents) {
  return project.layers.filter(layer => contents[layer.id]?.kind === 'raster');
}
export const resourceKey = ref => ref ? ref.kind + ':' + ref.id : '';
export const rasterRef = layer => layer ? {kind:layer.resource.kind,id:layer.resource.id} : undefined;
export function rasterGridBounds(descriptor) {
  const t=descriptor?.transform,w=descriptor?.width,h=descriptor?.height;
  if(!t||t.length<6||!Number.isSafeInteger(w)||!Number.isSafeInteger(h)||w<1||h<1)return undefined;
  const corners=[[0,0],[w,0],[0,h],[w,h]].map(([col,row])=>[t[0]*col+t[1]*row+t[2],t[3]*col+t[4]*row+t[5]]);
  if(corners.some(point=>point.some(value=>!Number.isFinite(value))))return undefined;
  return [Math.min(...corners.map(p=>p[0])),Math.min(...corners.map(p=>p[1])),Math.max(...corners.map(p=>p[0])),Math.max(...corners.map(p=>p[1]))];
}
export function gridDefaults(descriptor) {
  // Descriptor.bounds is the WGS84 display extent, not grid coordinates.
  const t=descriptor?.transform, bounds=rasterGridBounds(descriptor);
  if(t&&bounds&&t[1]===0&&t[3]===0&&t[0]>0&&t[4]===-t[0])return {crs:descriptor.crs,bounds:[...bounds],cell_size:t[0]};
  return {crs:'EPSG:32650',bounds:['','','',''],cell_size:''};
}
export function gridError(grid) {
  if(!grid?.crs?.trim())return '请填写目标坐标系';
  if(!Number.isFinite(grid.cell_size)||grid.cell_size<=0)return '像元大小必须为正数';
  if(!Array.isArray(grid.bounds)||grid.bounds.length!==4||grid.bounds.some(v=>typeof v!=='number'||!Number.isFinite(v)))return '请完整填写目标坐标系中的西、南、东、北';
  const [w,s,e,n]=grid.bounds;if(w>=e||s>=n)return '目标范围需要西 < 东、南 < 北';
  const dimensions=[(e-w)/grid.cell_size,(n-s)/grid.cell_size];
  if(dimensions.some(v=>v<1||Math.abs(v-Math.round(v))>1e-7))return '范围宽高必须为像元大小的正整数倍';
  if(dimensions.some(v=>!Number.isFinite(v)||v>=2**31))return '目标网格超出支持的 GeoTIFF 尺寸';
  return '';
}
export function algebraFormError(values, layers, contents, align=false) {
  const find=ref=>layers.find(l=>resourceKey(l.resource)===resourceKey(ref));
  const source=find(values.source), rows=values.rasters||[];
  if(align||values.source){if(!source)return '请选择有效的输入栅格';}
  else if(!rows.length)return '请添加至少一个输入图层';
  if(values.reference&&!find(values.reference))return '参考栅格已失效，请重新选择';
  if(values.grid&&values.reference)return '目标网格与参考栅格只能选择一种';
  if(align&&!values.grid&&!values.reference)return '请填写目标网格或选择参考栅格';
  if(values.grid){const error=gridError(values.grid);if(error)return error;}
  const coverage=values.minimum_valid_coverage??0;
  if(typeof coverage!=='number'||!Number.isFinite(coverage)||coverage<0||coverage>1)return '有效源覆盖比例须为 0–1';
  if(coverage>0&&values.resampling!=='average')return '有效源覆盖比例仅用于面积平均';
  if(align)return !Number.isSafeInteger(values.band)||values.band<1||values.band>(contents[source.id]?.descriptor?.count||0)?'波段编号超出来源范围':'';
  if(!values.expression?.trim())return '请填写栅格表达式';
  const variables=new Set();
  if(source){for(let band=1;band<=(contents[source.id]?.descriptor?.count||0);band++)variables.add('B'+band);}
  else{
    if(rows.length>8)return '最多使用 8 个输入图层';
    for(const row of rows){
      const layer=find(row);
      if(!layer)return '输入图层已失效，请重新选择';
      if(!/^[A-Za-z][A-Za-z0-9_]{0,31}$/.test(row.alias)||rasterFunctions.has(row.alias)||reservedAliases.has(row.alias)||/^B\d+$/.test(row.alias))return '变量名须以英文字母开头，不能使用函数名、保留字或 B 加波段编号';
      if(variables.has(row.alias))return '图层变量名不能重复';variables.add(row.alias);
      if(!Number.isSafeInteger(row.band)||row.band<1||row.band>(contents[layer.id]?.descriptor?.count||0))return row.alias+'：波段编号超出来源范围';
    }
    if(!values.grid&&!values.reference){
      const descriptors=rows.map(row=>contents[find(row).id].descriptor),first=descriptors[0];
      if(descriptors.some(d=>d.crs!==first.crs||d.width!==first.width||d.height!==first.height||JSON.stringify(d.transform)!==JSON.stringify(first.transform)))return '输入网格不一致，请选择参考栅格或自定义目标网格';
    }
  }
  const names=values.expression.match(/(?<![\w.])[A-Za-z][A-Za-z0-9_]*/g)||[];
  const unknown=names.find(name=>!variables.has(name)&&!rasterFunctions.has(name));
  if(unknown)return '未知'+(source?'波段':'图层变量')+'：'+unknown;
  if(!source&&rows.some(row=>!names.includes(row.alias)))return '请移除公式未使用的图层变量';
  return '';
}

// High-confidence hints surfaced by GIS descriptors. The service also checks
// native band tags at execution; absence of a hint is not a safety override.
export function isDiscreteBand(descriptor, band) {
  if (!descriptor || !Number.isInteger(band) || band<1) return false;
  if (['mask','classification'].includes(descriptor.role) || descriptor.provenance?.spectral?.mask_indices?.includes(band)) return true;
  if (descriptor.count===1 && descriptor.provenance?.spectral?.continuous_semantics==='interpolated_binary_fraction') return false;
  const labels=[descriptor.bands?.find(b=>b.index===band)?.name, ...(descriptor.count===1?[descriptor.name]:[])];
  return labels.some(name=>typeof name==='string' && /(?:^|[^a-z0-9])(?:qa(?:\d+|\s*(?:pixel|radsat|aerosol|band|flags?))?|bqa|fmask|scl|categorical|class(?:es|ification)?|land\s*cover|cloud\s*mask|mask|alpha|质量|分类|掩膜|透明|土地利用)(?:$|[^a-z0-9])/i.test(name.replace(/[_-]+/g,' ')));
}
