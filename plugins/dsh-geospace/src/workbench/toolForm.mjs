export function resolveInput(schema, node) {
  if (node?.$ref) return resolveInput(schema, schema.$defs?.[node.$ref.split('/').at(-1)]);
  if (node?.anyOf) return resolveInput(schema, node.anyOf.find(value => value.type !== 'null'));
  return node || {};
}

export function formKind(key, node, toolId) {
  if (node.type === 'object' && node.properties?.kind && node.properties?.id) return 'reference';
  if (key === 'bbox' && node.type === 'array' && node.minItems === 4 && node.maxItems === 4 && node.prefixItems?.every(item => item.type === 'number')) return 'bbox';
  if (key === 'quality_values' && node.type === 'array' && node.items?.type === 'integer') return 'integers';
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
      if (['gte', 'lte'].includes(values.operator) && (typeof values.value !== 'number' || !['number', 'mixed'].includes(field.type))) return 'value：大小比较需要数值字段和数值';
    } else if (Object.hasOwn(values, 'operator') || Object.hasOwn(values, 'value')) return 'field：请先选择字段';
  }
  return '';
}
