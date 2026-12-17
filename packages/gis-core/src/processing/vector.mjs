/** Host-neutral vector engine. No DOM, DSH, network, filesystem or model calls. */
import proj4 from 'proj4';
import GeoJSONReader from 'jsts/org/locationtech/jts/io/GeoJSONReader.js';
import GeoJSONWriter from 'jsts/org/locationtech/jts/io/GeoJSONWriter.js';
import BufferOp from 'jsts/org/locationtech/jts/operation/buffer/BufferOp.js';
import UnaryUnionOp from 'jsts/org/locationtech/jts/operation/union/UnaryUnionOp.js';
import OverlayOp from 'jsts/org/locationtech/jts/operation/overlay/OverlayOp.js';
import RelateOp from 'jsts/org/locationtech/jts/operation/relate/RelateOp.js';
import IsValidOp from 'jsts/org/locationtech/jts/operation/valid/IsValidOp.js';
import { browserContract as contract } from './contract.mjs';
import { caseFold } from './caseFold.mjs';

const reader = new GeoJSONReader(), writer = new GeoJSONWriter();
const types = new Set(['Point', 'MultiPoint', 'LineString', 'MultiLineString', 'Polygon', 'MultiPolygon']);
const fail = message => { throw new Error(message); };
const finite = value => typeof value === 'number' && Number.isFinite(value) && (!Number.isInteger(value) || Number.isSafeInteger(value));
const bytes = value => new TextEncoder().encode(JSON.stringify(value)).byteLength;
function jsonSafe(value, depth = 0) {
  if (depth > 64) fail('数据嵌套过深，请使用 GIS 服务');
  if (typeof value === 'number' && !finite(value)) fail('数据含非有限数或超出安全范围的整数');
  if (Array.isArray(value)) value.forEach(item => jsonSafe(item, depth + 1));
  else if (value && typeof value === 'object') Object.values(value).forEach(item => jsonSafe(item, depth + 1));
  else if (value !== null && !['number', 'string', 'boolean'].includes(typeof value)) fail('输入必须是完整 JSON 数据');
}
export function coordinates(value, visit) {
  if (!Array.isArray(value) || !value.length) fail('几何坐标不能为空');
  if (typeof value[0] === 'number') visit(value);
  else value.forEach(item => coordinates(item, visit));
}
function geometry(value, budget) {
  if (!value || !types.has(value.type)) fail('仅支持非空点、线、面及对应多部件几何');
  if (value.crs) fail('几何请先转换为 WGS84');
  const position = p => {
    if (![2, 3].includes(p.length) || !p.every(finite) || p[0] < -180 || p[0] > 180 || p[1] < -90 || p[1] > 90) fail('坐标必须是有限的 WGS84 经度、纬度');
    if (++budget.vertices > contract.limits.vertices) fail('顶点超过浏览器上限，请选择 GIS 服务');
  };
  const sequence = (path, minimum, ring = false) => {
    if (!Array.isArray(path) || path.length < minimum) fail('坐标序列长度不足');
    path.forEach(position);
    if (path.some(p => p.length !== path[0].length)) fail('坐标维数不一致');
    if (ring && JSON.stringify(path[0]) !== JSON.stringify(path.at(-1))) fail('面环必须闭合');
  };
  const polygon = rings => {
    if (!Array.isArray(rings) || !rings.length) fail('面必须包含外环');
    rings.forEach(ring => sequence(ring, 4, true));
  };
  const c = value.coordinates;
  if (value.type === 'Point') position(c);
  else if (value.type === 'MultiPoint') sequence(c, 1);
  else if (value.type === 'LineString') sequence(c, 2);
  else if (value.type === 'Polygon') polygon(c);
  else {
    if (!Array.isArray(c) || !c.length) fail('多部件几何不能为空');
    c.forEach(part => value.type === 'MultiLineString' ? sequence(part, 2) : polygon(part));
  }
  const parsed = reader.read(value);
  if (parsed.isEmpty() || !IsValidOp.isValid(parsed)) fail('几何拓扑无效，请先修复');
  return parsed;
}
export function validateCollection(value, budget = { vertices: 0 }) {
  jsonSafe(value);
  if (value?.type !== 'FeatureCollection' || !Array.isArray(value.features)) fail('需要完整的 GeoJSON 要素集合');
  if (value.crs && !['EPSG:4326', 'OGC:CRS84', 'urn:ogc:def:crs:OGC:1.3:CRS84', 'urn:ogc:def:crs:EPSG::4326'].includes(value.crs.properties?.name)) fail('输入请先转换为 WGS84');
  if (value.features.length > contract.limits.features) fail('要素超过浏览器上限，请选择 GIS 服务');
  value.features.forEach(feature => {
    if (feature?.type !== 'Feature' || feature.properties !== null && (typeof feature.properties !== 'object' || Array.isArray(feature.properties))) fail('要素属性必须为对象或 null');
    geometry(feature.geometry, budget);
  });
  return value;
}
function mapped(geometry, transform) {
  const map = c => typeof c[0] === 'number' ? transform(c) : c.map(map);
  return { type: geometry.type, coordinates: map(geometry.coordinates) };
}
function union(geometries) {
  return UnaryUnionOp.union(reader.read({ type: 'GeometryCollection', geometries: geometries.map(g => writer.write(g)) }));
}
function typedEqual(a, b) {
  if (typeof a !== typeof b || (a === null) !== (b === null) || Array.isArray(a) !== Array.isArray(b)) return false;
  if (!a || typeof a !== 'object') return a === b;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every(k => Object.hasOwn(b, k) && typedEqual(a[k], b[k]));
}
function query(input, source) {
  const supplied = input.field != null;
  if (supplied && (typeof input.field !== 'string' || !['eq', 'contains', 'gt', 'gte', 'lt', 'lte'].includes(input.operator) || !Object.hasOwn(input, 'value'))) fail('字段、比较方式和比较值必须同时提供');
  if (!supplied && (Object.hasOwn(input, 'operator') || Object.hasOwn(input, 'value'))) fail('请先选择属性字段');
  const values = source.features.filter(f => f.properties && Object.hasOwn(f.properties, input.field)).map(f => f.properties[input.field]);
  if (supplied && !values.length) fail('字段不属于当前图层');
  if (['gt', 'gte', 'lt', 'lte'].includes(input.operator) && (!finite(input.value) || !values.some(v => typeof v === 'number'))) fail('数值比较需要数值字段和有限数值');
  if (input.operator === 'contains' && (typeof input.value !== 'string' || !values.some(v => typeof v === 'string'))) fail('包含比较需要字符串字段和值');
  let region;
  if (input.bbox != null) {
    const b = input.bbox;
    if (!Array.isArray(b) || b.length !== 4 || !b.every(finite) || !(-180 <= b[0] && b[0] < b[2] && b[2] <= 180 && -90 <= b[1] && b[1] < b[3] && b[3] <= 90)) fail('范围必须为 WGS84 的西、南、东、北，且有正面积');
    region = reader.read({ type: 'Polygon', coordinates: [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]], [b[0], b[1]]]] });
  }
  const features = source.features.filter(feature => {
    if (region && !RelateOp.intersects(reader.read(feature.geometry), region)) return false;
    if (!supplied) return true;
    if (!feature.properties || !Object.hasOwn(feature.properties, input.field)) return false;
    const v = feature.properties[input.field];
    return input.operator === 'eq' ? typedEqual(v, input.value) : input.operator === 'contains' ? typeof v === 'string' && caseFold(v).includes(caseFold(input.value)) : typeof v === 'number' && (input.operator === 'gt' ? v > input.value : input.operator === 'lt' ? v < input.value : input.operator === 'gte' ? v >= input.value : v <= input.value);
  });
  const filters = { ...(input.bbox == null ? {} : { bbox: input.bbox }), ...(supplied ? { field: input.field, operator: input.operator, value: input.value } : {}) };
  return { type: 'FeatureCollection', features: structuredClone(features), metadata: { total_count: source.features.length, matched_count: features.length, filters, source: input.source || { kind: 'dataset', id: input.dataset_id }, ...(input.source?.kind === 'artifact' ? {} : { dataset_id: input.source?.id || input.dataset_id }) } };
}
function buffer(input, source) {
  const distance = input.distance, unit = input.unit ?? 'm', dissolve = input.dissolve ?? true;
  if (!finite(distance) || distance <= 0 || !['m', 'km'].includes(unit) || typeof dissolve !== 'boolean') fail('请输入合法的缓冲距离、单位与融合选项');
  const metres = distance * (unit === 'km' ? 1000 : 1);
  if (metres > 100000) fail('缓冲距离最多 100 千米');
  if (source.features.length > contract.limits.buffer_features) fail(`输入 ${source.features.length} 个要素，浏览器缓冲最多 ${contract.limits.buffer_features} 个。请改用 GIS 服务融合缓冲、按属性过滤或分批处理。`);
  let west = Infinity, east = -Infinity, south = Infinity, north = -Infinity;
  const zones = new Set();
  source.features.forEach(f => coordinates(f.geometry.coordinates, p => { west = Math.min(west, p[0]); east = Math.max(east, p[0]); south = Math.min(south, p[1]); north = Math.max(north, p[1]); zones.add(Math.min(60, Math.floor((p[0] + 180) / 6) + 1)); }));
  let crs = null;
  if (source.features.length) {
    if (south < -80 || north > 84 || east - west > 5 || north - south > 5 || zones.size !== 1 || south < 0 && north >= 0) fail('缓冲要求同一 UTM 分带、同一半球、纬度 -80–84°，范围跨度最多 5°');
    const far = Math.max(Math.abs(south), Math.abs(north)) + metres / 110000, span = metres / (110000 * Math.cos(far * Math.PI / 180));
    if (far >= 90 || west - span <= -180 || east + span >= 180) fail('缓冲可能跨日期变更线或到达极点');
    const zone = [...zones][0]; crs = 'EPSG:' + ((south >= 0 ? 32600 : 32700) + zone);
    const projection = `+proj=utm +zone=${zone} ${south < 0 ? '+south ' : ''}+datum=WGS84 +units=m +no_defs`;
    const forward = p => proj4('EPSG:4326', projection, p.slice(0, 2)), backward = p => proj4(projection, 'EPSG:4326', p.slice(0, 2));
    const buffers = source.features.map(f => {
      const g = reader.read(mapped(f.geometry, forward));
      if (g.isEmpty() || !IsValidOp.isValid(g)) fail('投影后几何拓扑无效');
      return BufferOp.bufferOp(g, metres, 32);
    });
    const outputs = (dissolve ? [union(buffers)] : buffers).map((g, index) => {
      const value = mapped(writer.write(g), backward);
      let min = Infinity, max = -Infinity;
      coordinates(value.coordinates, p => { min = Math.min(min, p[0]); max = Math.max(max, p[0]); if (!(p[0] > -180 && p[0] < 180 && p[1] > -90 && p[1] < 90)) fail('缓冲结果跨日期变更线或到达极点'); });
      if (max - min > 180) fail('缓冲结果跨日期变更线');
      const f = dissolve ? { type: 'Feature', properties: null } : structuredClone(source.features[index]);
      delete f.bbox;
      return { ...f, geometry: value, provenance: dissolve ? { source_indices: buffers.map((_, i) => i) } : { source_index: index, source_id: f.id ?? null } };
    });
    return { type: 'FeatureCollection', features: outputs, metadata: { distance_m: metres, unit, distance, dissolve, source_crs: 'EPSG:4326', output_crs: 'EPSG:4326', source_count: source.features.length, calculation_crs: crs } };
  }
  return { type: 'FeatureCollection', features: [], metadata: { distance_m: metres, unit, distance, dissolve, source_crs: 'EPSG:4326', output_crs: 'EPSG:4326', source_count: 0, calculation_crs: null } };
}
function intersection(left, right) {
  if (right.features.some(f => !['Polygon', 'MultiPolygon'].includes(f.geometry.type))) fail('裁剪区域只能包含面或多部件面');
  for (const collection of [left, right]) collection.features.forEach(f => coordinates(f.geometry.coordinates, p => { if (p.length !== 2) fail('三维坐标相交请使用 GIS 服务，以保留高程'); }));
  const features = [];
  if (right.features.length && left.features.length) {
    const mask = union(right.features.map(f => reader.read(f.geometry)));
    if (!IsValidOp.isValid(mask)) fail('融合后的面掩膜无效');
    for (const [index, feature] of left.features.entries()) {
      const parts = [];
      const collect = g => { if (g.isEmpty()) return; if (g.getGeometryType() === 'GeometryCollection') { for (let i = 0; i < g.getNumGeometries(); i++) collect(g.getGeometryN(i)); } else parts.push(g); };
      collect(OverlayOp.intersection(reader.read(feature.geometry), mask));
      for (const [splitIndex, part] of parts.entries()) {
        const copy = structuredClone(feature); delete copy.bbox;
        features.push({ ...copy, geometry: writer.write(part), provenance: { source_index: index, source_id: feature.id ?? null, split_index: splitIndex, split_count: parts.length } });
        if (features.length > contract.limits.features) fail('相交结果超过浏览器要素上限');
      }
    }
  }
  return { type: 'FeatureCollection', features, metadata: { source_count: left.features.length, mask_count: right.features.length, matched_count: features.length, mask_dissolved: true } };
}
export function executeVector({ tool_id, tool_version, input, collections }) {
  if (!['vector.buffer','vector.query','vector.intersection'].includes(tool_id) || contract.tools[tool_id] !== tool_version) fail('浏览器引擎不支持此工具版本');
  jsonSafe(input);
  const slots = tool_id === 'vector.intersection' ? ['left', 'right'] : ['source'];
  if (Object.keys(collections || {}).some(k => !slots.includes(k)) || slots.some(k => !Object.hasOwn(collections || {}, k))) fail('缺少或多余的输入图层');
  if (bytes(collections) > contract.limits.input_bytes) fail('输入超过浏览器 8 MiB 上限，请选择 GIS 服务');
  const budget = { vertices: 0 };
  slots.forEach(slot => validateCollection(collections[slot], budget));
  const allowed = tool_id === 'vector.buffer' ? ['source', 'distance', 'unit', 'dissolve'] : tool_id === 'vector.query' ? ['source', 'dataset_id', 'bbox', 'field', 'operator', 'value'] : slots;
  if (Object.keys(input).some(k => !allowed.includes(k))) fail('工具参数包含未支持的字段');
  for (const slot of slots) {
    const ref = input[slot];
    if (tool_id === 'vector.query' && slot === 'source' && ref == null && typeof input.dataset_id === 'string' && input.dataset_id.length > 0 && input.dataset_id.length <= 128) continue;
    if (!ref || !['dataset', 'artifact'].includes(ref.kind) || typeof ref.id !== 'string' || !ref.id.length || ref.id.length > 128 || Object.keys(ref).some(k => !['kind', 'id'].includes(k))) fail('需要合法的矢量数据引用');
  }
  if (tool_id === 'vector.query' && input.source != null && input.dataset_id != null) fail('只能提供一个输入图层');
  const result = tool_id === 'vector.buffer' ? buffer(input, collections.source) : tool_id === 'vector.query' ? query(input, collections.source) : intersection(collections.left, collections.right);
  validateCollection(result);
  if (bytes(result) > contract.limits.output_bytes) fail('结果超过浏览器 8 MiB 上限，请选择 GIS 服务');
  return result;
}
