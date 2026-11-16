export const ATTRIBUTE_ROW_HEIGHT = 28;
export const ATTRIBUTE_HEADER_HEIGHT = 30;

export function attributeFeatures(geojson) {
  return geojson?.type === 'FeatureCollection' && Array.isArray(geojson.features) ? geojson.features : [];
}
export function attributeColumns(features) {
  const columns = new Set();
  for (const feature of features) {
    if (feature?.properties && typeof feature.properties === 'object') {
      for (const key of Object.keys(feature.properties)) columns.add(key);
    }
  }
  return [...columns];
}
export function attributeValue(feature, column) {
  const properties = feature?.properties;
  return properties && Object.prototype.hasOwnProperty.call(properties, column) ? properties[column] : undefined;
}
export function formatAttribute(value) {
  if (value === undefined) return '';
  if (value === null) return 'NULL';
  if (typeof value === 'object') return JSON.stringify(value) ?? '';
  return String(value);
}
// Different types have a deterministic order; strings are never coerced to numbers.
function rank(value) {
  return typeof value === 'boolean' ? 0 : typeof value === 'number' ? 1 : typeof value === 'string' ? 2 : 3;
}
export function compareAttributes(a, b) {
  if (a == null || b == null) return a == null && b == null ? 0 : a == null ? 1 : -1;
  const typeOrder = rank(a) - rank(b);
  if (typeOrder) return typeOrder;
  if (typeof a === 'number') {
    if (Number.isNaN(a) || Number.isNaN(b)) return Number.isNaN(a) === Number.isNaN(b) ? 0 : Number.isNaN(a) ? 1 : -1;
    return a < b ? -1 : a > b ? 1 : 0;
  }
  const left = formatAttribute(a), right = formatAttribute(b);
  return left < right ? -1 : left > right ? 1 : 0;
}
export function sortAttributeIndices(features, column, direction = 'asc') {
  const indices = features.map((_, index) => index);
  if (column === null || column === undefined) return indices;
  const sign = direction === 'desc' ? -1 : 1;
  return indices.sort((a, b) => {
    const left = attributeValue(features[a], column), right = attributeValue(features[b], column);
    // Keep empty values at the end in either direction, with original order for ties.
    const result = left == null || right == null ? compareAttributes(left, right) : sign * compareAttributes(left, right);
    return result || a - b;
  });
}
// Selection always uses original feature positions, never sorted row numbers or IDs.
export function selectAttributeRange(indices, selected, anchor, target, additive = false) {
  const end = indices.indexOf(target), start = indices.indexOf(anchor);
  if (end < 0) return [...selected];
  const range = start < 0 ? [target] : indices.slice(Math.min(start, end), Math.max(start, end) + 1);
  return [...new Set([...(additive ? selected : []), ...range])];
}
export function attributeVirtualRange(count, scrollTop, viewportHeight, rowHeight = ATTRIBUTE_ROW_HEIGHT, overscan = 6) {
  if (!Number.isFinite(rowHeight) || rowHeight <= 0) throw new RangeError('rowHeight must be positive');
  const total = Math.max(0, Math.floor(count));
  const top = Math.max(0, Number.isFinite(scrollTop) ? scrollTop : 0);
  const height = Math.max(0, Number.isFinite(viewportHeight) ? viewportHeight : 0);
  const padding = Math.max(0, Math.floor(overscan));
  const start = Math.min(total, Math.max(0, Math.floor(top / rowHeight) - padding));
  const end = Math.min(total, Math.max(start, Math.ceil((top + height) / rowHeight) + padding));
  return { start, end, before: start * rowHeight, after: (total - end) * rowHeight };
}
