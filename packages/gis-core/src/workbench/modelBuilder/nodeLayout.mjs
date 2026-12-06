import {inputPorts, partitionToolFields} from './referencePorts.mjs';

export const NODE_WIDTH = 286;
export const COLLAPSED_HEIGHT = 40;
export const HEADER_HEIGHT = 36;

export const PORT_TONES = {
  vector: { label: '矢量', color: 'var(--gs-port-vector)', shape: 'circle' },
  raster: { label: '栅格', color: 'var(--gs-port-raster)', shape: 'square' },
  cloud: { label: '云场景', color: 'var(--gs-port-cloud)', shape: 'dashed' },
  document: { label: '文档', color: 'var(--gs-port-document)', shape: 'diamond' },
  number: { label: '数值', color: 'var(--gs-port-number)', shape: 'dot' },
  integer: { label: '整数', color: 'var(--gs-port-number)', shape: 'dot' },
  string: { label: '文本', color: 'var(--gs-port-string)', shape: 'dot' },
  boolean: { label: '布尔', color: 'var(--gs-port-boolean)', shape: 'dot' },
  any_scalar: { label: '标量', color: 'var(--gs-port-number)', shape: 'dot' },
  any: { label: '成果', color: 'var(--gs-muted)', shape: 'circle' },
};

export const GROUP_COLORS = [
  { id: 'slate', label: '石板灰' },
  { id: 'blue', label: '海蓝色' },
  { id: 'amber', label: '琥珀橙' },
  { id: 'emerald', label: '翠绿色' },
  { id: 'violet', label: '紫罗兰' },
  { id: 'rose', label: '玫瑰红' },
];

export function toolCategoryTone(toolId = '') {
  if (toolId.startsWith('earthengine.')) return 'cloud';
  if (toolId.startsWith('map.')) return 'cartography';
  if (toolId.startsWith('terrain.')) return 'terrain';
  if (toolId.startsWith('insar.')) return 'insar';
  if (toolId.startsWith('raster.')) return 'raster';
  if (toolId.startsWith('vector.')) return 'vector';
  return 'general';
}

export function estimateNodeBox(node, tool, edges = []) {
  if (node?.collapsed) return { width: NODE_WIDTH, height: COLLAPSED_HEIGHT };
  if (node?.kind === 'input') return { width: 264, height: 124 };
  if (node?.kind === 'param') return { width: 256, height: 122 };
  if (node?.kind === 'output') return { width: 264, height: 126 };
  const ports = inputPorts(tool, node);
  const { referenceLists, inlineFields, overflowFields } = partitionToolFields(tool, node, edges);
  const dataRows = ports.length + referenceLists.length;
  const paramRows = inlineFields.reduce((acc, f) => acc + (f.widgetKind === 'expression' ? 2.2 : f.widgetKind === 'query_value' ? 1.8 : 1), 0);
  const footer = overflowFields.length ? 34 : 14;
  return {
    width: NODE_WIDTH,
    height: Math.round(HEADER_HEIGHT + 34 + dataRows * 32 + paramRows * 34 + footer),
  };
}

export function fallbackPortPoint(node, tool, portName, isOutput = false, edges = []) {
  const box = estimateNodeBox(node, tool, edges);
  const pos = node?.position || { x: 0, y: 0 };
  if (node?.collapsed) {
    return { x: pos.x + (isOutput ? box.width : 0), y: pos.y + COLLAPSED_HEIGHT / 2 };
  }
  if (isOutput) {
    return { x: pos.x + box.width, y: pos.y + HEADER_HEIGHT + 18 };
  }
  if (node?.kind === 'output') {
    return { x: pos.x, y: pos.y + HEADER_HEIGHT + 22 };
  }
  const dataPorts = inputPorts(tool, node);
  const dataIndex = dataPorts.findIndex(port => port.name === portName);
  if (dataIndex >= 0) {
    return { x: pos.x, y: pos.y + HEADER_HEIGHT + 22 + dataIndex * 32 };
  }
  const { inlineFields } = partitionToolFields(tool, node, edges);
  const paramIndex = inlineFields.findIndex(field => field.key === portName);
  const baseY = HEADER_HEIGHT + 24 + dataPorts.length * 32 + 12;
  return { x: pos.x, y: pos.y + baseY + Math.max(paramIndex, 0) * 34 };
}

export function wireGeometry(a, b) {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const offset = dx >= 24
    ? Math.min(220, Math.max(52, dx * 0.48))
    : Math.min(260, Math.max(84, Math.abs(dx) * 0.45 + Math.abs(dy) * 0.22));
  const c1x = a.x + offset;
  const c1y = a.y;
  const c2x = b.x - offset;
  const c2y = b.y;
  const d = `M ${a.x} ${a.y} C ${c1x} ${c1y}, ${c2x} ${c2y}, ${b.x} ${b.y}`;
  // Cubic Bezier midpoint at t = 0.5
  const mid = {
    x: 0.125 * a.x + 0.375 * c1x + 0.375 * c2x + 0.125 * b.x,
    y: 0.125 * a.y + 0.375 * c1y + 0.375 * c2y + 0.125 * b.y,
  };
  return { d, mid };
}

export function nodesInGroup(group, nodes, sizeOf) {
  const gx1 = group.position.x;
  const gy1 = group.position.y;
  const gx2 = gx1 + group.size.width;
  const gy2 = gy1 + group.size.height;
  return nodes.filter(node => {
    const size = sizeOf(node);
    const cx = node.position.x + size.width / 2;
    const cy = node.position.y + size.height / 2;
    return cx >= gx1 && cx <= gx2 && cy >= gy1 && cy <= gy2;
  }).map(node => node.id);
}

export function snapCoord(value, enabled, step = 20) {
  return enabled ? Math.round(value / step) * step : value;
}

export function findOpenPosition(graph, preferred, boxSize = { width: NODE_WIDTH, height: 150 }, catalog = [], { avoidGroups = false } = {}) {
  const tools = new Map((Array.isArray(catalog) ? catalog : Object.values(catalog)).map(t => [t.id, t]));
  const obstacles = [
    ...(graph.nodes || []).map(n => {
      const box = estimateNodeBox(n, tools.get(n.tool_id), graph.edges || []);
      return { x: n.position.x, y: n.position.y, width: box.width, height: box.height };
    }),
    ...(graph.notes || []).map(note => ({ x: note.position.x, y: note.position.y, width: note.size.width, height: note.size.height })),
    ...(avoidGroups ? (graph.groups || []).map(g => ({ x: g.position.x, y: g.position.y, width: g.size.width, height: g.size.height })) : []),
  ];
  const pad = 22;
  const collides = (x, y) => obstacles.some(obs =>
    x < obs.x + obs.width + pad &&
    x + boxSize.width + pad > obs.x &&
    y < obs.y + obs.height + pad &&
    y + boxSize.height + pad > obs.y
  );
  const startX = Math.max(24, Math.min(19400, Math.round((preferred?.x ?? 60) / 20) * 20));
  const startY = Math.max(24, Math.min(19400, Math.round((preferred?.y ?? 60) / 20) * 20));
  if (!collides(startX, startY)) return { x: startX, y: startY };
  for (let row = 0; row < 12; row++) {
    for (let col = 0; col < 6; col++) {
      const cx = Math.max(24, Math.min(19400, startX + col * (boxSize.width + 40)));
      const cy = Math.max(24, Math.min(19400, startY + row * (Math.max(140, boxSize.height) + 28)));
      if (!collides(cx, cy)) return { x: cx, y: cy };
    }
  }
  return { x: startX + 40, y: startY + 40 };
}
