import {socketName} from './processing.mjs';
import {resolveInput} from '../toolForm.mjs';

export const FIELD_LABELS = {
  source: '输入图层',
  left: '输入图层',
  right: '裁剪区域',
  mask: '裁剪区域',
  reference: '参考栅格',
  distance: '缓冲距离',
  unit: '单位',
  dissolve: '融合相邻区域',
  field: '属性字段',
  operator: '比较方式',
  value: '比较值',
  band: '波段',
  bands: '波段列表',
  band_a: '第一波段',
  band_b: '第二波段',
  index: '指数',
  threshold: '阈值',
  minimum: '下限',
  maximum: '上限',
  red_band: '红光波段',
  nir_band: '近红外波段',
  elevation_unit: '高程单位',
  negative_reflectance: '负反射率处理',
  target_crs: '目标坐标系',
  title: '地图标题',
  subtitle: '副标题',
  scheme: '分级方式',
  classes: '分级数量',
  cmap: '色带',
  preset: '画布规格',
  fmt: '输出格式',
  dpi: '分辨率 (DPI)',
  opacity: '透明度',
  quantity: '形变量类型',
  positive_direction: '正值方向',
  sign: '符号约定',
  absolute_threshold_mm: '形变阈值（毫米）',
  tolerance_degrees: '简化容差（度）',
  overlay: '叠加 / 连接图层',
  overlays: '叠加图层',
  rasters: '指标栅格',
  zones: '分区面图层',
  predicate: '空间关系',
  invert: '反选结果',
  join_type: '连接类型',
  match_mode: '匹配方式',
  target_field: '输入连接字段',
  join_field: '被连接字段',
  group_field: '分组字段',
  maximum_distance: '最大搜索距离（米）',
  tolerance: '简化容差（米）',
  iterations: '平滑次数',
  spacing: '采样间距（米）',
  include_end: '包含终点',
  cell_size: '单元大小',
  padding: '范围扩展距离（米）',
  distances: '缓冲半径列表（米）',
  expression: '栅格表达式',
  breaks: '分界值列表',
  new_values: '对应新值列表',
  unmatched: '未匹配像元',
  window_size: '邻域窗口边长（像元）',
  statistic: '统计量',
  ignore_nodata: '忽略 NoData',
  crop: '裁剪到掩膜范围',
  all_touched: '包括与边界接触的像元',
  connectivity: '连通方式',
  resampling: '重采样方法',
  minimum_valid_coverage: '有效源覆盖比例',
  before: '前期图层',
  after: '后期图层',
  before_band: '前期波段',
  after_band: '后期波段',
  collection_id: 'GEE 数据集',
  start: '开始日期',
  end: '结束日期（不含）',
  band_preset: '波段组合方案',
  scale_m: '空间分辨率（米）',
  max_cloud_percent: '最大云量上限（%）',
  reducer: '合成方法',
  bins: '直方图分箱数',
  value_min: '值域下限',
  value_max: '值域上限',
  radius: '搜索半径',
  weight_field: '权重字段',
  area_unit: '面积单位',
  azimuth: '太阳方位角',
  altitude: '太阳高度角',
  z_factor: '高程系数',
  multidirectional: '多向光照',
  components: '主成分数',
  clusters: '聚类数量',
  max_features: '最大要素数',
  max_regions: '最大区域数',
  direction: '标准化方向',
  constant_policy: '常数处理方式',
  search_radius: '搜索半径',
  closest_count: '最近邻数量',
  background_cost: '背景成本',
  road_cost: '道路成本',
  cost_field: '成本字段',
  class_field: '分类字段',
  allow_corner_cutting: '允许斜向穿角',
  maximum_cost: '最大累积成本',
  scene: '云端场景',
};

export const OPTION_LABELS = {
  m: '米',
  km: '千米',
  mm: '毫米',
  cm: '厘米',
  degree: '度',
  percent: '百分比',
  eq: '等于',
  gt: '大于',
  gte: '大于等于',
  lt: '小于',
  lte: '小于等于',
  contains: '包含',
  displacement: '累计形变',
  velocity: '形变速率',
  within: '在内部',
  covers: '覆盖（含边界）',
  intersects: '相交',
  touches: '接触',
  overlaps: '重叠',
  disjoint: '不相交',
  left: '保留全部输入',
  inner: '仅保留匹配项',
  first: '首个匹配',
  all: '全部匹配（一对多）',
  nodata: '设为 NoData',
  keep: '保留原值',
  mask: '屏蔽负反射率像元',
  allow_clipped: '允许负值并裁切',
  mean: '均值',
  sum: '总和',
  min: '最小值',
  max: '最大值',
  std: '总体标准差',
  range: '极差',
  count: '有效像元数',
  nearest: '最近邻',
  bilinear: '双线性',
  cubic: '三次卷积',
  average: '面积平均',
  above: '大于等于阈值 (水体提取)',
  below: '小于等于阈值',
  all_6band: '全6波段 (B2,B3,B4,B8,B11,B12)',
  water_4band: '水体4波段 (B3,B4,B8,B11)',
  rgb_nir: '10m基础4波段 (B2,B3,B4,B8)',
  median: '中值合成 (Median)',
  p25: '25%分位合成 (P25)',
  positive: '正向（越大越优）',
  negative: '负向（越小越优）',
  zero: '设为 0',
  one: '设为 1',
  '4': '4 邻域（边相接）',
  '8': '8 邻域（边或角相接）',
  web: '网页图 (Web)',
  print: '印刷图 (A4 横版)',
  a4_portrait: 'A4 竖版',
  poster: '海报',
  slide: '演示幻灯片',
  square: '方形图',
  thumbnail: '缩略图',
  natural_breaks: '自然断点',
  quantile: '分位数',
  equal: '等间距',
  categorical: '分类设色',
  manual: '手动分级',
};

export const PARAM_TYPE_LABELS = {
  number: '数值',
  integer: '整数',
  string: '文本',
  boolean: '布尔',
  any_scalar: '标量',
};

export const DATA_KIND_LABELS = {
  vector: '矢量',
  raster: '栅格',
  cloud: '云场景',
  document: '文档',
  any: '成果',
};

const CORE_INLINE_KEYS = [
  'title', 'field', 'scheme', 'classes', 'cmap', 'band', 'preset', 'fmt',
  'expression', 'distance', 'unit', 'dissolve', 'resampling', 'target_crs',
  'operator', 'value', 'threshold', 'window_size', 'statistic',
];

const GRID_TOOL_IDS = new Set([
  'raster.align',
  'raster.calculator',
  'raster.change_matrix',
  'raster.kernel_density',
  'raster.road_cost',
  'raster.weighted_mean',
]);

export function defaultParamValue(valueType) {
  if (valueType === 'boolean') return false;
  if (valueType === 'string') return '';
  return 0;
}

export function inputPorts(tool, node) {
  return [
    ...(tool?.ports || []),
    ...(tool?.reference_lists || []).flatMap(slot =>
      (Array.isArray(node?.parameters?.[slot]) ? node.parameters[slot] : []).map((row, index) => ({
        name: slot + ':' + index,
        kind: tool.reference_list_types?.[slot] || (slot === 'rasters' ? 'raster' : 'vector'),
        required: true,
        label: socketName(node?.parameters,slot,index) || row?.alias || (FIELD_LABELS[slot] || slot) + ' ' + (index + 1),
      })),
    ),
  ];
}

export function clearBinding(parameters, path) {
  const next = structuredClone(parameters || {});
  const [slot, index] = path.split(':');
  if (index === undefined) delete next[slot];
  else if (next[slot]?.[Number(index)]) {
    for (const key of ['id', 'kind', 'version', 'node_id']) delete next[slot][Number(index)][key];
  }
  return next;
}

export function portDisplayLabel(tool, port) {
  if (!port) return '';
  if (port.kind === 'cloud') return '云端场景';
  if (port.name?.includes(':')) return port.label || port.name;
  const schema = tool?.input_schema || {};
  const resolved = schema.properties?.[port.name] ? resolveInput(schema, schema.properties[port.name]) : {};
  return resolved['x-geospace-label'] || FIELD_LABELS[port.name] || resolved.title || port.label || port.name;
}

export function paramKindForField(tool, key, resolved) {
  if (tool?.id === 'vector.query' && key === 'value') return 'any_scalar';
  if (['integer', 'number', 'string', 'boolean'].includes(resolved?.type)) return resolved.type;
  return null;
}

export function paramTypeCompatible(paramValueType, targetParamKind) {
  if (!paramValueType || !targetParamKind) return false;
  if (targetParamKind === 'any_scalar') return ['number', 'integer', 'string', 'boolean'].includes(paramValueType);
  if (targetParamKind === 'number') return paramValueType === 'number' || paramValueType === 'integer';
  return paramValueType === targetParamKind;
}

export function toolParameterFields(tool) {
  if (!tool || tool.id==='qgis.run') return [];
  const schema = tool.input_schema || {};
  const ports = tool.ports || [];
  const requiredSet = new Set(schema.required || []);
  const result = [];
  for (const [key, raw] of Object.entries(schema.properties || {})) {
    if (ports.some(p => p.name === key)) continue;
    if (schema.properties.source && ['geometry', 'coordinate'].includes(key)) continue;
    if (key === 'dataset_id' && schema.properties.source) continue;
    const resolved = resolveInput(schema, raw);
    const label = resolved['x-geospace-label'] || FIELD_LABELS[key] || resolved.title || key;
    const isReferenceList = Boolean(tool.reference_lists?.includes(key));
    const isGrid = key === 'grid' && GRID_TOOL_IDS.has(tool.id);
    const paramKind = isReferenceList || isGrid ? null : paramKindForField(tool, key, resolved);
    let widgetKind = 'json';
    if (isReferenceList) widgetKind = 'reference_list';
    else if (isGrid) widgetKind = 'grid';
    else if (tool.id === 'vector.query' && key === 'value') widgetKind = 'query_value';
    else if (resolved.enum || resolved.const !== undefined) widgetKind = 'enum';
    else if (resolved.type === 'boolean') widgetKind = 'boolean';
    else if (['distances', 'breaks', 'new_values', 'bands'].includes(key) && resolved.type === 'array' && ['integer', 'number'].includes(resolved.items?.type)) widgetKind = 'number_list';
    else if (key === 'expression') widgetKind = 'expression';
    else if (['number', 'integer', 'string'].includes(resolved.type)) widgetKind = resolved.type;
    result.push({
      key,
      raw,
      resolved,
      label,
      required: requiredSet.has(key),
      isReferenceList,
      isGrid,
      paramKind,
      widgetKind,
    });
  }
  return result;
}

export function partitionToolFields(tool, node, edges = []) {
  const all = toolParameterFields(tool);
  const referenceLists = all.filter(field => field.isReferenceList);
  const candidates = all.filter(field => !field.isReferenceList);
  const wiredKeys = new Set(edges.filter(edge => edge.target === node?.id).map(edge => edge.target_port));
  const simpleCount = candidates.filter(f => !f.isGrid && f.widgetKind !== 'json').length;
  const isHeavy = candidates.length > 8;
  const inlineFields = [];
  const overflowFields = [];
  for (const field of candidates) {
    if (field.isGrid || field.widgetKind === 'json') {
      overflowFields.push(field);
      continue;
    }
    const wired = wiredKeys.has(field.key);
    const current = node?.parameters?.[field.key];
    const hasCustom = current !== undefined && current !== field.resolved?.default;
    if (!isHeavy || field.required || wired || hasCustom || (CORE_INLINE_KEYS.includes(field.key) && inlineFields.length < 6)) {
      inlineFields.push(field);
    } else {
      overflowFields.push(field);
    }
  }
  if (isHeavy && inlineFields.length === 0 && simpleCount > 0) {
    const first = overflowFields.find(f => !f.isGrid && f.widgetKind !== 'json');
    if (first) {
      inlineFields.push(first);
      overflowFields.splice(overflowFields.indexOf(first), 1);
    }
  }
  return { referenceLists, inlineFields, overflowFields };
}
