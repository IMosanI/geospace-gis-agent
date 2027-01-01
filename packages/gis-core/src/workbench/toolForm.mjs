export function resolveInput(schema, node) {
  if (node?.$ref) {
    const { $ref, ...annotations } = node;
    return { ...resolveInput(schema, schema.$defs?.[$ref.split('/').at(-1)]), ...annotations };
  }
  if (node?.anyOf) {
    const { anyOf, ...annotations } = node;
    return { ...resolveInput(schema, anyOf.find(value => value.type !== 'null')), ...annotations };
  }
  return node || {};
}

const geometryDimensions = {Point:0,MultiPoint:0,LineString:1,MultiLineString:1,Polygon:2,MultiPolygon:2};
export function referenceGeometryCompatible(node, types = [], sourceTypes = []) {
  const dimensions = new Set(types.map(type=>geometryDimensions[type]));
  if (node['x-geospace-homogeneous-geometry'] && dimensions.size > 1) return false;
  if (node['x-geospace-max-dimension-from'] && types.length && sourceTypes.length &&
      Math.max(...dimensions) > Math.max(...sourceTypes.map(type=>geometryDimensions[type]))) return false;
  return true;
}

export function formKind(key, node, toolId) {
  if (node.type === 'object' && node.properties?.kind && node.properties?.id) return 'reference';
  if (key === 'bbox' && node.type === 'array' && node.minItems === 4 && node.maxItems === 4 && node.prefixItems?.every(item => item.type === 'number')) return 'bbox';
  if (key === 'quality_values' && node.type === 'array' && node.items?.type === 'integer') return 'integers';
  if (node.type === 'array' && ['number','integer'].includes(node.items?.type)) return 'numbers';
  if (toolId === 'vector.query' && key === 'value') return 'query-value';
  return ['string', 'number', 'integer', 'boolean'].includes(node.type) ? node.type : 'unsupported';
}

export function parseScalar(raw, type) {
  if (type === 'null') return null;
  if (type === 'string') return raw;
  if (!String(raw).trim()) return undefined;
  if (type === 'boolean') return raw === 'true' ? true : raw === 'false' ? false : undefined;
  const value = Number(raw);
  return Number.isFinite(value) ? value : undefined;
}

export function parseIntegerList(raw, maxItems = 32) {
  if (!raw.trim()) return { value: undefined };
  const parts = raw.split(',').map(value => value.trim());
  if (parts.length > maxItems || parts.some(value => !/^\d+$/.test(value) || !Number.isSafeInteger(Number(value)) || Number(value) > 255)) return { error: '请输入 0–255 的整数，用逗号分隔，最多 ' + maxItems + ' 项' };
  return { value: parts.map(Number) };
}

export function queryFieldValues(values, field) {
  const next = { ...values };
  delete next.value;
  if (field === undefined) { delete next.field; delete next.operator; }
  else { next.field = field; next.operator = 'eq'; }
  return next;
}

export function initialScalarValue(key, raw, node, required) {
  if (key === 'elevation_unit') return undefined;
  const value = raw.default ?? node.default;
  if (value !== undefined && value !== null) return value;
  return required && node.enum?.length ? node.enum[0] : undefined;
}

export function preferredLayer(layers, initialLayerId) {
  return layers.find(layer => layer.id === initialLayerId) || layers[0];
}

export function imageryBandError(toolId, values, count) {
  if (toolId === 'raster.class_majority') return count != null && values.band > count ? '分类波段超出输入影像的范围' : '';
  if (!['raster.band_subset','raster.pca','raster.kmeans','raster.percent_stretch','raster.histogram_equalization'].includes(toolId)) return '';
  const bands = values.bands;
  if (bands?.some(index=>!Number.isInteger(index) || index < 1 || index > (count ?? 16))) return '所选波段超出输入影像的范围';
  if (bands && new Set(bands).size !== bands.length) return '输入波段不能重复';
  const size = bands?.length ?? count;
  if (toolId === 'raster.pca' && size != null && (size < 2 || values.components > size)) return 'PCA 至少需要两个输入波段，输出主成分数不能超过输入波段数';
  return '';
}

export function validateForm(schema, values, toolId, queryFields = [], availableReferences) {
  for (const [key, raw] of Object.entries(schema.properties || {})) {
    if (['coordinate', 'geometry'].includes(key) || key === 'dataset_id' && schema.properties.source) continue;
    const node = resolveInput(schema, raw), kind = formKind(key, node, toolId), value = values[key];
    if (schema.required?.includes(key) && kind === 'unsupported') return key + '：此必填参数尚不支持，请通过 GIS 助手调用';
    if (value === undefined || value === null) {
      if (schema.required?.includes(key)) return key + '：请填写必填参数';
      continue;
    }
    if (kind === 'reference' && (!value.id || !value.kind)) return key + '：请选择图层';
    if (kind === 'reference' && availableReferences && !availableReferences[key]?.some(ref => ref.id === value.id && ref.kind === value.kind)) return key + '：输入图层已失效，请重新选择';
    if (node.enum && !node.enum.includes(value)) return key + '：请选择允许的选项';
    if (kind === 'number' || kind === 'integer') {
      if (typeof value !== 'number' || !Number.isFinite(value) || kind === 'integer' && !Number.isSafeInteger(value)) return key + '：请输入有效' + (kind === 'integer' ? '整数' : '数值');
      if (node.minimum !== undefined && value < node.minimum || node.maximum !== undefined && value > node.maximum || node.exclusiveMinimum !== undefined && value <= node.exclusiveMinimum || node.exclusiveMaximum !== undefined && value >= node.exclusiveMaximum) return key + '：数值超出允许范围';
    }
    if (kind === 'string' && node.minLength !== undefined && value.length < node.minLength) return key + '：内容太短';
    if (kind === 'bbox') {
      const latitude = toolId === 'raster.clip' ? 85 : 90;
      if (!Array.isArray(value) || value.length !== 4 || value.some(item => typeof item !== 'number' || !Number.isFinite(item))) return 'bbox：请完整填写西、南、东、北四个坐标';
      const [west, south, east, north] = value;
      if (!(-180 <= west && west < east && east <= 180 && -latitude <= south && south < north && north <= latitude)) return 'bbox：经纬度须在允许范围内，且西 < 东、南 < 北';
    }
    if (kind === 'integers' && (!Array.isArray(value) || value.length > (node.maxItems ?? 32) || value.some(item => !Number.isSafeInteger(item) || item < 0 || item > 255))) return key + '：请输入有效整数列表';
    if (kind === 'numbers' && (!Array.isArray(value) || value.length < (node.minItems??0) || value.length > (node.maxItems??1000) || value.some(item=>typeof item!=='number'||!Number.isFinite(item)||node.items?.type==='integer'&&!Number.isSafeInteger(item)))) return key+'：请输入符合项数要求的有限数值列表';
  }
  if (['vector.buffer', 'vector.query'].includes(toolId) && !values.source && !values.dataset_id) return 'source：请选择输入图层';
  if (toolId === 'vector.query') {
    if (values.field !== undefined) {
      const field = queryFields.find(item => item.name === values.field);
      if (!field) return 'field：请选择当前图层的字段';
      if (!values.operator || !Object.hasOwn(values, 'value')) return 'value：请选择比较方式并填写比较值';
      if (!['string', 'number', 'boolean'].includes(typeof values.value) && values.value !== null) return 'value：比较值须为标量';
      if (typeof values.value === 'number' && !Number.isFinite(values.value)) return 'value：请输入有限数值';
      if (field.type !== 'mixed' && (field.type === 'null' ? values.value !== null : typeof values.value !== field.type)) return 'value：比较值类型须与字段类型一致';
      if (values.operator === 'contains' && (typeof values.value !== 'string' || !['string', 'mixed'].includes(field.type))) return 'value：包含比较需要字符串字段和字符串值';
      if (['gt', 'gte', 'lt', 'lte'].includes(values.operator) && (typeof values.value !== 'number' || !['number', 'mixed'].includes(field.type))) return 'value：大小比较需要数值字段和数值';
    } else if (Object.hasOwn(values, 'operator') || Object.hasOwn(values, 'value')) return 'field：请先选择字段';
  }
  if(['vector.multiple_ring_buffer','vector.summarize_nearby'].includes(toolId)&&values.distances?.some((value,index)=>value<=0||value>100000||index>0&&value<=values.distances[index-1]))return 'distances：距离必须严格递增，范围为 0–100000 米';
  if(toolId==='raster.reclassify'&&values.breaks&&values.new_values&&(values.breaks.some((value,index)=>index>0&&value<=values.breaks[index-1])||values.new_values.length!==values.breaks.length-1))return 'breaks：分界值必须严格递增，新值数量必须少一项';
  if(toolId==='raster.focal'&&values.window_size%2===0)return 'window_size：窗口边长必须是奇数';
  return '';
}

const cartographyBasic = new Set(['source', 'title', 'subtitle', 'source_label']);
const cartographyTheme = new Set(['field', 'scheme', 'classes', 'breaks', 'class_min', 'cmap', 'symbol', 'band', 'rgb', 'categorical', 'category_labels', 'category_colors', 'stretch', 'stretch_pct']);
const cartographyLayout = new Set(['layout_style','legend_columns','editable_svg','axis_labels', 'preset', 'fmt', 'dpi', 'figsize', 'output', 'legend', 'scalebar', 'north_arrow', 'graticule']);
export function cartographyGroup(key) {
  return cartographyBasic.has(key) ? 'basic' : cartographyTheme.has(key) ? 'theme' : cartographyLayout.has(key) ? 'layout' : 'advanced';
}

export function cartographyKind(key, node) {
  if (['field', 'normalize_by', 'size_field', 'label_field'].includes(key)) return 'field';
  if (['category_labels','category_colors'].includes(key) && node.type === 'object') return key;
  if (node.type === 'array' && ['breaks', 'rgb', 'stretch_pct', 'figsize', 'extent'].includes(key)) return 'numbers';
  if (key === 'basemap' && node.type === 'array') return 'basemap';
  if (key === 'overlays' && node.type === 'array') return 'overlays';
  return formKind(key, node, 'map.thematic');
}

export function parseCategoryLabels(raw, colors = false) {
  const trimmed = String(raw ?? '').trim();
  if (!trimmed) return { value: undefined };
  const map = {};
  const entries = trimmed.split(/\r?\n|；|;/).map(item => item.trim()).filter(Boolean);
  if (entries.length > (colors ? 32 : 64)) return { error: colors ? '最多填写 32 项类别颜色' : '最多填写 64 项类别标签映射' };
  for (const entry of entries) {
    const match = entry.match(/^([^=:：]+)\s*[=:：]\s*(.+)$/);
    if (!match) return { error: '每行请使用“数值=标签”格式，例如 0=持续非水体' };
    const key=match[1].trim();
    if (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(key)) return { error: '类别编码必须是有限数值' };
    const code = Number(key);
    const label = match[2].trim();
    if (!Number.isFinite(code)) return { error: '类别编码必须是有限数值' };
    if (!label || label.length > 80 || /[\x00-\x08\x0b-\x1f]/.test(label)) return { error: '类别标签须为 1–80 个有效字符' };
    if (colors && !/^#[0-9a-f]{6}$/i.test(label)) return { error: '每个类别颜色须使用 #RRGGBB 格式' };
    if (Object.hasOwn(map,String(code))) return { error: '类别编码重复' };
    map[String(code)] = label;
  }
  return { value: map };
}

export function parseNumberList(raw, { length, maxItems = 12, integer = false } = {}) {
  if (!raw.trim()) return { value: undefined };
  const parts = raw.split(',').map(item => item.trim());
  const values = parts.map(Number);
  if (parts.some(item => !/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(item)) || values.some(item => !Number.isFinite(item) || integer && !Number.isSafeInteger(item))) return { error: integer ? '请输入逗号分隔的整数' : '请输入逗号分隔的有限数值' };
  if (length !== undefined && values.length !== length || values.length > maxItems) return { error: length ? '需要 ' + length + ' 项数值' : '最多 ' + maxItems + ' 项数值' };
  return { value: values };
}

export function cartographySourceValues(values, reference) {
  const next = { ...values };
  if (reference) next.source = reference; else delete next.source;
  for (const key of ['field','normalize_by','size_field','label_field','breaks','class_min','symbol','rgb','band','categorical','category_colors','category_labels','vmin','vmax','gamma','nodata','stretch','stretch_pct']) delete next[key];
  return next;
}

const canvasPresets = { web: [10, 7.5, 96], print: [11.69, 8.27, 300], a4_portrait: [8.27, 11.69, 300], poster: [16.54, 11.69, 300], slide: [13.33, 7.5, 200], square: [8, 8, 300], thumbnail: [4, 3, 96] };
export function validateCartographyForm(schema, values, toolId, fields = [], references = {}, bandCount) {
  const basicError = validateForm(schema, values, toolId, fields, references);
  if (basicError) return basicError;
  for (const [key, raw] of Object.entries(schema.properties || {})) {
    const node = resolveInput(schema, raw), kind = cartographyKind(key, node), value = values[key];
    if (kind === 'unsupported') return key + '：此制图参数尚不支持，请通过 GIS 助手调用';
    if (value === undefined || value === null) continue;
    if (kind === 'string' && (typeof value !== 'string' || node.maxLength !== undefined && value.length > node.maxLength)) return key + '：文字超出允许长度';
    if (kind === 'field') {
      if (key === 'normalize_by' && value === 'area') continue;
      const field = fields.find(item => item.name === value);
      if (!field) return key + '：请选择当前数据中存在的字段';
      if (['normalize_by', 'size_field'].includes(key) && !['number', 'mixed'].includes(field.type)) return key + '：需要数值字段';
    }
    if (kind === 'numbers') {
      if (!Array.isArray(value) || !value.length || value.some(item => typeof item !== 'number' || !Number.isFinite(item))) return key + '：请完整填写有限数值';
      if (node.minItems !== undefined && value.length < node.minItems || node.maxItems !== undefined && value.length > node.maxItems) return key + '：数值项数不符';
      if (key === 'rgb' && value.some(item => !Number.isSafeInteger(item) || item < 1 || item > 16 || bandCount !== undefined && item > bandCount)) return 'rgb：波段必须是来源中存在的整数编号';
      if (key === 'stretch_pct' && !(0 <= value[0] && value[0] < value[1] && value[1] <= 100)) return 'stretch_pct：百分位须满足 0 ≤ 下限 < 上限 ≤ 100';
      if (key === 'extent' && !(-180 <= value[0] && value[0] < value[2] && value[2] <= 180 && -90 <= value[1] && value[1] < value[3] && value[3] <= 90 && value[2] - value[0] <= 180)) return 'extent：需要有效 WGS84 西、南、东、北范围，跨度不能超过 180°';
    }
    if (kind === 'basemap' && (!Array.isArray(value) || value.length > (node.maxItems ?? 6) || new Set(value).size !== value.length || value.some(item => !node.items.enum.includes(item)))) return 'basemap：请选择支持的背景要素';
    if (kind === 'overlays' && (!Array.isArray(value) || value.length > (node.maxItems ?? 4) || value.some(item => !references.overlays?.some(ref => ref.kind === item.kind && ref.id === item.id)))) return 'overlays：最多选择 4 个有效矢量图层';
    if (kind === 'category_labels' || kind === 'category_colors') {
      if (typeof value !== 'object' || Array.isArray(value) || Object.keys(value).length > (kind === 'category_colors' ? 32 : 64)) return 'category_labels：类别标签映射最多包含 64 项';
      for (const [k, v] of Object.entries(value)) {
        if (!String(k).trim() || !Number.isFinite(Number(k))) return 'category_labels：类别编码必须是有限数值';
        if (kind === 'category_colors' && !/^#[0-9a-f]{6}$/i.test(v)) return 'category_colors：需使用 #RRGGBB 颜色';
        if (typeof v !== 'string' || !v.trim() || v.trim().length > 80 || /[\x00-\x08\x0b-\x1f]/.test(v)) return 'category_labels：类别标签须为 1–80 个有效字符';
      }
    }
  }
  if (toolId === 'map.thematic') {
    const scheme = values.method ?? values.scheme;
    if (scheme === 'manual' && (!values.breaks?.length || values.breaks.some((item, index, list) => index && list[index - 1] >= item))) return 'breaks：手动分级需要严格递增的分界值';
    if (values.class_min != null && (scheme !== 'manual' || values.field == null || values.class_min > values.breaks?.[0])) return 'class_min：固定下限需要手动分级、专题字段且不超过第一分界值';
    if (values.normalize_by !== undefined && values.normalize_by !== null && (values.field === undefined || values.field === null)) return 'normalize_by：请先选择专题字段';
    if (scheme === 'categorical' && values.normalize_by !== undefined && values.normalize_by !== null) return 'normalize_by：类别分级不能归一化';
    if (values.size_min > values.size_max) return 'size_min：最小符号面积不能大于最大值';
    const field = fields.find(item => item.name === values.field);
    if (field && !['number', 'mixed', 'null'].includes(field.type) && scheme !== 'categorical') return 'scheme：文字或布尔字段请选择类别分级';
  }
  if (toolId === 'map.raster') {
    if (bandCount !== undefined && values.band > bandCount) return 'band：波段超出当前来源';
    const hasMin = values.vmin !== undefined && values.vmin !== null, hasMax = values.vmax !== undefined && values.vmax !== null;
    if (hasMin !== hasMax || hasMin && values.vmin >= values.vmax) return 'vmin：显示下限和上限须一起填写，且下限 < 上限';
    if (values.category_colors != null && (!values.categorical || !Object.keys(values.category_colors).length)) return 'category_colors：固定配色要求类别模式与非空颜色映射';
    if (values.categorical && (values.rgb !== undefined && values.rgb !== null || (values.gamma ?? 1) !== 1 || hasMin)) return 'categorical：类别栅格不能使用 RGB、伽马调整或连续范围';
  }
  for (const key of ['background', 'edge_color', 'missing_color']) if (values[key] !== undefined && !/^#[0-9a-fA-F]{6}$/.test(values[key])) return key + '：请使用六位十六进制颜色';
  for (const key of ['title', 'subtitle', 'source_label', 'legend_title']) if (values[key] && /[\x00-\x08\x0b-\x1f]/.test(values[key])) return key + '：文字包含不支持的控制字符';
  const [presetWidth, presetHeight, presetDpi] = canvasPresets[values.preset || 'web'] || canvasPresets.web;
  const [width, height] = values.figsize || [presetWidth, presetHeight], dpi = values.dpi || presetDpi;
  if (!(width >= 2 && width <= 24 && height >= 2 && height <= 24) || width * height * dpi * dpi > 20_000_000) return 'figsize：宽高须在 2–24 英寸内，总像素最多 2000 万';
  if (values.output && (/[\/\\:\x00-\x1f]/.test(values.output) || ['.', '..'].includes(values.output))) return 'output：只填写文件名，不能填写路径';
  if (values.output?.includes('.') && !(values.fmt==='tiff'?/[.]tiff?$/i.test(values.output):values.output.toLowerCase().endsWith('.' + (values.fmt || 'png')))) return 'output：文件扩展名须与输出格式一致';
  return '';
}

export function mapDownloadName(name, result = {}, mediaType = '') {
  if (result.type === 'MapLayout' && typeof result.filename === 'string' && result.filename) name = result.filename;
  const mediaExtensions = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/svg+xml': 'svg', 'application/pdf': 'pdf', 'image/tiff': 'tif' };
  const format = result.fmt || result.format;
  const extension = ['png', 'svg', 'pdf', 'jpg', 'tiff'].includes(format) ? format : mediaExtensions[mediaType.split(';')[0]] || (result.type === 'RasterResult' || result.kind === 'raster' ? 'tif' : result.kind === 'vector' ? 'geojson' : 'svg');
  return name.replace(/[.](?:json|geojson|png|svg|pdf|jpg|jpeg|tif|tiff)$/i, '') + '.' + extension;
}

export function toolGeometryTypes(toolId,key,node={}){
 const polygons=['Polygon','MultiPolygon'],lines=['LineString','MultiLineString'];
 if(['vector.dissolve','vector.difference'].includes(toolId)||toolId==='vector.intersection'&&key==='right')return polygons;
 const overlayTools=['vector.overlay_intersection','vector.union','vector.identity','vector.symmetric_difference'];
 return node['x-geospace-geometry-types'] ?? (['vector.simplify_degrees','vector.vertices'].includes(toolId)?lines:overlayTools.includes(toolId)||toolId==='vector.boundary'||toolId==='vector.summarize_within'&&key==='source'||toolId==='raster.clip_mask'&&key==='mask'||toolId==='raster.zonal'&&key==='zones'?polygons:['vector.voronoi','vector.delaunay'].includes(toolId)?['Point']:['vector.smooth','vector.extract_vertices','vector.points_along','vector.simplify'].includes(toolId)?[...polygons,...lines]:null);
}

export function cartographyRevision(task, projectId, toolId, schema) {
  if (!task || task.project_id !== projectId || task.request?.tool_id !== toolId || !['map.thematic','map.raster'].includes(toolId)) return null;
  const input=task.request.input;
  if (!input || typeof input !== 'object' || Array.isArray(input) || !input.source?.id) return null;
  const values=Object.fromEntries(Object.keys(schema.properties||{}).filter(key=>Object.hasOwn(input,key)).map(key=>[key,structuredClone(input[key])]));
  return {values,name:(task.request.output_name||'专题图').slice(0,190)+' · 修订',implementation:task.request.implementation_id||'python'};
}
