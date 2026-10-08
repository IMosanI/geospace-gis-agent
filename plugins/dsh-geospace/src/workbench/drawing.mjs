export const MAX_DRAWING_FEATURES = 1000;
export const MAX_DRAWING_BYTES = 1024 * 1024;
const modes = ['Point', 'LineString', 'Polygon'];
const modeNames = { Point: '点', LineString: '线', Polygon: '面' };

export function initialDrawing() {
  return { mode: 'Point', features: [], vertices: [], history: [], error: '' };
}

function coordinate(value) {
  return Array.isArray(value) && value.length === 2 && value.every(item => typeof item === 'number' && Number.isFinite(item)) && value[0] >= -180 && value[0] <= 180 && value[1] >= -90 && value[1] <= 90;
}

export function finishError(state) {
  const minimum = state.mode === 'Polygon' ? 3 : 2;
  if (state.mode === 'Point') return '点要素在点击地图时直接加入草稿';
  if (state.vertices.length < minimum || new Set(state.vertices.map(point => point.join(','))).size < minimum) return modeNames[state.mode] + '至少需要 ' + minimum + ' 个不同顶点';
  const edgeCount = state.mode === 'Polygon' ? state.vertices.length : state.vertices.length - 1;
  for (let index = 0; index < edgeCount; index++) {
    if (Math.abs(state.vertices[index][0] - state.vertices[(index + 1) % state.vertices.length][0]) > 180) return '跨日期线请分开绘制';
  }
  if (state.mode === 'Polygon') {
    let area = 0;
    const origin = state.vertices[0];
    for (let index = 0; index < state.vertices.length; index++) {
      const current = state.vertices[index], next = state.vertices[(index + 1) % state.vertices.length];
      area += (current[0]-origin[0])*(next[1]-origin[1]) - (next[0]-origin[0])*(current[1]-origin[1]);
    }
    if (area === 0) return '面顶点不能共线或形成零面积';
  }
  return '';
}

function feature(state, action, geometry) {
  return { type: 'Feature', id: action.id, properties: { name: action.name?.trim() || modeNames[state.mode] + (state.features.length + 1) }, geometry };
}

export function drawingReducer(state, action) {
  const fail = error => ({ ...state, error });
  const update = (patch, inverse) => ({ ...state, ...patch, history: [...state.history, inverse], error: '' });
  if (action.type === 'mode') {
    if (!modes.includes(action.mode)) return state;
    if (state.vertices.length) return fail('请先完成或取消当前要素，再切换类型');
    return { ...state, mode: action.mode, error: '' };
  }
  if (action.type === 'click') {
    if (!coordinate(action.coordinates)) return fail('地图坐标必须是有效 WGS84 经纬度');
    if (state.features.length >= MAX_DRAWING_FEATURES) return fail('每次绘制最多保存 1000 个要素');
    const point = [...action.coordinates];
    if (state.mode !== 'Point') {
      if (state.vertices.length && Math.abs(state.vertices.at(-1)[0] - point[0]) > 180) return fail('跨日期线请分开绘制');
      return update({ vertices: [...state.vertices, point] }, { type: 'vertex', mode: state.mode });
    }
    if (!action.id) return fail('点要素缺少稳定标识');
    return update({ features: [...state.features, feature(state, action, { type: 'Point', coordinates: point })] }, { type: 'feature' });
  }
  if (action.type === 'finish') {
    const error = finishError(state);
    if (error) return fail(error);
    if (!action.id) return fail('要素缺少稳定标识');
    if (state.features.length >= MAX_DRAWING_FEATURES) return fail('每次绘制最多保存 1000 个要素');
    const vertices = state.vertices;
    const geometry = state.mode === 'Polygon' ? { type: 'Polygon', coordinates: [[...vertices, [...vertices[0]]]] } : { type: 'LineString', coordinates: vertices };
    return update({ features: [...state.features, feature(state, action, geometry)], vertices: [] }, { type: 'finish', vertices, mode: state.mode });
  }
  if (action.type === 'cancel') return state.vertices.length ? update({ vertices: [] }, { type: 'cancel', vertices: state.vertices, mode: state.mode }) : state;
  if (action.type === 'clear') return state.features.length || state.vertices.length ? update({ features: [], vertices: [] }, { type: 'clear', features: state.features, vertices: state.vertices, mode: state.mode }) : state;
  if (action.type === 'undo') {
    const inverse = state.history.at(-1);
    if (!inverse) return state;
    const next = { ...state, history: state.history.slice(0, -1), error: '' };
    if (inverse.type === 'vertex') { next.vertices = state.vertices.slice(0, -1); next.mode = inverse.mode; }
    if (inverse.type === 'feature') next.features = state.features.slice(0, -1);
    if (inverse.type === 'finish') { next.features = state.features.slice(0, -1); next.vertices = inverse.vertices; next.mode = inverse.mode; }
    if (inverse.type === 'cancel') { next.vertices = inverse.vertices; next.mode = inverse.mode; }
    if (inverse.type === 'clear') { next.features = inverse.features; next.vertices = inverse.vertices; next.mode = inverse.mode; }
    return next;
  }
  return state;
}

export function drawingCollection(state) {
  return { type: 'FeatureCollection', features: state.features };
}

export function drawingPreview(state) {
  if (!state.features.length && !state.vertices.length) return null;
  const features = state.features.map(item => ({ ...item, properties: { ...item.properties, draft: true } }));
  if (state.vertices.length >= 2) features.push({ type: 'Feature', id: 'drawing-open-path', properties: { draft: true, unfinished: true }, geometry: { type: 'LineString', coordinates: state.vertices } });
  state.vertices.forEach((point, index) => features.push({ type: 'Feature', id: 'drawing-vertex-' + index, properties: { draft: true, unfinished: true }, geometry: { type: 'Point', coordinates: point } }));
  return { type: 'FeatureCollection', features, metadata: { status: 'drawing_preview' } };
}

export function drawingPayloadError(payload) {
  if (!payload.name?.trim() || payload.name.length > 200) return '请输入 1–200 字符的图层名称';
  if (!payload.geojson.features.length || payload.geojson.features.length > MAX_DRAWING_FEATURES) return '保存需要 1–1000 个已完成要素';
  if (new TextEncoder().encode(JSON.stringify({ request_key: '0'.repeat(36), ...payload })).byteLength > MAX_DRAWING_BYTES) return '绘制内容超过 1 MiB，请撤销部分要素或顶点';
  return '';
}

export function drawingSubmission(previous, payload, createKey, projectId = '') {
  const fingerprint = JSON.stringify([projectId, payload]);
  return previous?.fingerprint === fingerprint ? previous : { fingerprint, request_key: createKey() };
}
