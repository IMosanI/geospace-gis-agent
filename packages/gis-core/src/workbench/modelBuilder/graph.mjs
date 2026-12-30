import {outputKind as resultKind} from './processing.mjs';
import {inputPorts, toolParameterFields, paramTypeCompatible, defaultParamValue} from './referencePorts.mjs';
import {estimateNodeBox, findOpenPosition} from './nodeLayout.mjs';
import {browserContracts, contractFor} from '../../processing/contract.mjs';

export const modelBrowserEngine = tool => tool && typeof tool.version === 'string' ? contractFor(tool) : undefined;
const validImplementation = node => node.implementation_id == null || node.implementation_id === '' || node.implementation_id === 'qgis' && ['vector.buffer','qgis.run'].includes(node.tool_id) || node.implementation_id === 'arcpy' && ['vector.buffer','vector.intersection','raster.stats','raster.reproject'].includes(node.tool_id) || node.implementation_id === 'python' || node.implementation_id === 'earthengine' && node.tool_id.startsWith('earthengine.') || browserContracts.some(engine => engine.id === node.implementation_id && Object.hasOwn(engine.tools, node.tool_id));

const limit = 256 * 1024;
const identifier = value => typeof value === "string" && /^[A-Za-z0-9-]{1,48}$/.test(value);
const kinds = new Set(["input", "param", "tool", "output"]);
const paramTypes = new Set(["number", "integer", "string", "boolean"]);
const groupColors = new Set(["slate", "blue", "amber", "emerald", "violet", "rose"]);
const uuid = () => globalThis.crypto.randomUUID();
const fail = message => { throw new Error(message); };
const text = (value, max = 200) => typeof value === "string" && value.length > 0 && value.length <= max;
const own = (object, keys) => Object.keys(object).every(key => keys.includes(key));
const plain = value => value !== null && typeof value === "object" && !Array.isArray(value);
const clamp = (value, min, max) => Math.max(min, Math.min(max, value));

function safeJson(value, depth = 0) {
  if (depth > 32) return false;
  if (value === null || typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (Array.isArray(value)) return value.every(item => safeJson(item, depth + 1));
  return plain(value) && Object.entries(value).every(([key, item]) => !["__proto__", "constructor", "prototype"].includes(key) && safeJson(item, depth + 1));
}

function validParamValue(valueType, value) {
  if (value === undefined || value === null) return true;
  if (valueType === "boolean") return typeof value === "boolean";
  if (valueType === "string") return typeof value === "string" && value.length <= 4000;
  if (valueType === "integer") return typeof value === "number" && Number.isSafeInteger(value);
  if (valueType === "number") return typeof value === "number" && Number.isFinite(value);
  return false;
}

function validPosition(position) {
  return plain(position) && own(position, ["x", "y"]) && Number.isFinite(position.x) && Number.isFinite(position.y) && position.x >= 0 && position.y >= 0 && position.x <= 20000 && position.y <= 20000;
}

function validSize(size) {
  return plain(size) && own(size, ["width", "height"]) && Number.isFinite(size.width) && Number.isFinite(size.height) && size.width >= 120 && size.height >= 80 && size.width <= 6000 && size.height <= 6000;
}

export function emptyGraph(name = "新建模型") {
  return { version: 1, name, nodes: [], edges: [] };
}

export function addNode(graph, kind, toolOrOptions) {
  if (graph.nodes.length >= 64) fail("节点数量不能超过 64");
  if (!kinds.has(kind)) fail("未知节点类型");
  const defaults = { input: "输入图层", param: "共享参数", tool: "工具", output: "输出" };
  const position = toolOrOptions?.position
    ? { x: clamp(toolOrOptions.position.x, 0, 20000), y: clamp(toolOrOptions.position.y, 0, 20000) }
    : { x: 80 + graph.nodes.length * 40, y: 100 };
  const node = {
    id: uuid(),
    kind,
    label: toolOrOptions?.label || toolOrOptions?.name || defaults[kind],
    position,
  };
  if (kind === "input" && toolOrOptions?.layer_id) {
    node.layer_id = toolOrOptions.layer_id;
  }
  if (kind === "param") {
    const valueType = paramTypes.has(toolOrOptions?.value_type) ? toolOrOptions.value_type : "number";
    node.value_type = valueType;
    node.value = toolOrOptions && Object.hasOwn(toolOrOptions, "value") ? toolOrOptions.value : defaultParamValue(valueType);
  }
  if (kind === "tool") {
    node.tool_id = toolOrOptions?.id || toolOrOptions?.tool_id || "";
    node.parameters = toolOrOptions?.parameters ? structuredClone(toolOrOptions.parameters) : {};
  }
  return { ...graph, nodes: [...graph.nodes, node] };
}

function levels(graph) {
  const ids = new Set(graph.nodes.map(node => node.id));
  const indegree = new Map(graph.nodes.map(node => [node.id, 0]));
  const rank = new Map(graph.nodes.map(node => [node.id, 0]));
  const outgoing = new Map(graph.nodes.map(node => [node.id, []]));
  for (const edge of graph.edges) {
    if (!ids.has(edge.source) || !ids.has(edge.target)) fail("连接引用了不存在的节点");
    indegree.set(edge.target, indegree.get(edge.target) + 1);
    outgoing.get(edge.source).push(edge.target);
  }
  const queue = graph.nodes.filter(node => indegree.get(node.id) === 0).map(node => node.id);
  for (let i = 0; i < queue.length; i++) {
    const id = queue[i];
    for (const target of outgoing.get(id)) {
      rank.set(target, Math.max(rank.get(target), rank.get(id) + 1));
      indegree.set(target, indegree.get(target) - 1);
      if (indegree.get(target) === 0) queue.push(target);
    }
  }
  if (queue.length !== graph.nodes.length) fail("模型包含循环连接");
  return rank;
}

export function connectNodes(graph, source, target, port) {
  const from = graph.nodes.find(node => node.id === source), to = graph.nodes.find(node => node.id === target);
  if (!from || !to) fail("连接节点不存在");
  if (source === target) fail("节点不能连接自身");
  if (from.kind === "output" || to.kind === "input" || to.kind === "param") fail("节点连接方向无效");
  if (from.kind === "param" && to.kind !== "tool") fail("共享参数只能连接到处理工具");
  if (!text(port) || (to.kind === "output" && port !== "source")) fail("输入端口无效");
  const result = { ...graph, edges: [...graph.edges.filter(edge => edge.target !== target || edge.target_port !== port), { id: uuid(), source, target, target_port: port }] };
  if (result.edges.length > 128) fail("连接数量不能超过 128");
  levels(result);
  return result;
}

export function removeNode(graph, id) {
  return { ...graph, nodes: graph.nodes.filter(node => node.id !== id), edges: graph.edges.filter(edge => edge.source !== id && edge.target !== id) };
}

export function removeNodes(graph, ids) {
  const drop = new Set(ids);
  return { ...graph, nodes: graph.nodes.filter(node => !drop.has(node.id)), edges: graph.edges.filter(edge => !drop.has(edge.source) && !drop.has(edge.target)) };
}

export function duplicateNodes(graph, ids) {
  const picked = graph.nodes.filter(node => ids.includes(node.id));
  if (!picked.length) return { graph, createdIds: [] };
  if (graph.nodes.length + picked.length > 64) fail("节点数量不能超过 64");
  const mapping = new Map();
  const clones = picked.map(node => {
    const copy = structuredClone(node);
    copy.id = uuid();
    copy.position = { x: clamp(copy.position.x + 36, 0, 20000), y: clamp(copy.position.y + 36, 0, 20000) };
    mapping.set(node.id, copy.id);
    return copy;
  });
  const internalEdges = graph.edges
    .filter(edge => mapping.has(edge.source) && mapping.has(edge.target))
    .map(edge => ({ id: uuid(), source: mapping.get(edge.source), target: mapping.get(edge.target), target_port: edge.target_port }));
  if (graph.edges.length + internalEdges.length > 128) fail("连接数量不能超过 128");
  return {
    graph: { ...graph, nodes: [...graph.nodes, ...clones], edges: [...graph.edges, ...internalEdges] },
    createdIds: clones.map(node => node.id),
  };
}

export function extractParamNode(graph, toolNodeId, field, value, position, catalog = []) {
  const toolNode = graph.nodes.find(node => node.id === toolNodeId && node.kind === "tool");
  if (!toolNode) fail("目标工具节点不存在");
  const valueType = field.paramKind === "any_scalar"
    ? (typeof value === "boolean" ? "boolean" : typeof value === "number" ? (Number.isInteger(value) ? "integer" : "number") : "string")
    : field.paramKind;
  if (!paramTypes.has(valueType)) fail("该参数不支持提取为共享参数");
  const initialValue = value !== undefined && value !== null ? value : (field.resolved?.default ?? defaultParamValue(valueType));
  const preferred = position || (toolNode.position.x >= 320
    ? { x: toolNode.position.x - 300, y: toolNode.position.y }
    : { x: toolNode.position.x, y: toolNode.position.y + 240 });
  const pos = position || findOpenPosition(graph, preferred, { width: 256, height: 126 }, catalog);
  let next = addNode(graph, "param", { label: field.label || field.key, value_type: valueType, value: initialValue, position: pos });
  const created = next.nodes.at(-1);
  next = {
    ...next,
    nodes: next.nodes.map(node => {
      if (node.id !== toolNodeId) return node;
      const parameters = { ...(node.parameters || {}) };
      delete parameters[field.key];
      return { ...node, parameters };
    }),
  };
  next = connectNodes(next, created.id, toolNodeId, field.key);
  return { graph: next, node: created };
}

export function addGroup(graph, init = {}) {
  const groups = Array.isArray(graph.groups) ? graph.groups : [];
  if (groups.length >= 24) fail("分组数量不能超过 24");
  const group = {
    id: uuid(),
    title: typeof init.title === "string" && init.title.trim() ? init.title.slice(0, 120) : "分组 " + (groups.length + 1),
    color: groupColors.has(init.color) ? init.color : "blue",
    position: { x: clamp(init.position?.x ?? 48, 0, 20000), y: clamp(init.position?.y ?? 48, 0, 20000) },
    size: { width: clamp(init.size?.width ?? 440, 120, 6000), height: clamp(init.size?.height ?? 300, 80, 6000) },
    note: typeof init.note === "string" ? init.note.slice(0, 1000) : "",
  };
  return { ...graph, groups: [...groups, group] };
}

export function updateGroup(graph, id, patch) {
  const groups = (graph.groups || []).map(group => {
    if (group.id !== id) return group;
    const next = { ...group, ...patch };
    if (next.position) next.position = { x: clamp(next.position.x, 0, 20000), y: clamp(next.position.y, 0, 20000) };
    if (next.size) next.size = { width: clamp(next.size.width, 120, 6000), height: clamp(next.size.height, 80, 6000) };
    return next;
  });
  return { ...graph, groups };
}

export function removeGroup(graph, id) {
  const groups = (graph.groups || []).filter(group => group.id !== id);
  const next = { ...graph };
  if (groups.length) next.groups = groups; else delete next.groups;
  return next;
}

export function wrapNodesInGroup(graph, nodeIds, catalog = [], title = "分析阶段") {
  const tools = new Map((Array.isArray(catalog) ? catalog : Object.values(catalog)).map(t => [t.id, t]));
  const targets = graph.nodes.filter(node => nodeIds.includes(node.id));
  if (!targets.length) return addGroup(graph, { title });
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const node of targets) {
    const box = estimateNodeBox(node, tools.get(node.tool_id), graph.edges);
    minX = Math.min(minX, node.position.x);
    minY = Math.min(minY, node.position.y);
    maxX = Math.max(maxX, node.position.x + box.width);
    maxY = Math.max(maxY, node.position.y + box.height);
  }
  const padX = 28, padTop = 48, padBottom = 28;
  return addGroup(graph, {
    title,
    position: { x: Math.max(0, minX - padX), y: Math.max(0, minY - padTop) },
    size: { width: Math.max(240, maxX - minX + padX * 2), height: Math.max(160, maxY - minY + padTop + padBottom) },
  });
}

export function addNote(graph, init = {}) {
  const notes = Array.isArray(graph.notes) ? graph.notes : [];
  if (notes.length >= 32) fail("备注数量不能超过 32");
  const note = {
    id: uuid(),
    title: typeof init.title === "string" && init.title.trim() ? init.title.slice(0, 120) : "工作流备注",
    text: typeof init.text === "string" ? init.text.slice(0, 2000) : "",
    color: groupColors.has(init.color) ? init.color : "amber",
    position: { x: clamp(init.position?.x ?? 96, 0, 20000), y: clamp(init.position?.y ?? 96, 0, 20000) },
    size: { width: clamp(init.size?.width ?? 250, 120, 6000), height: clamp(init.size?.height ?? 150, 80, 6000) },
  };
  return { ...graph, notes: [...notes, note] };
}

export function updateNote(graph, id, patch) {
  const notes = (graph.notes || []).map(note => {
    if (note.id !== id) return note;
    const next = { ...note, ...patch };
    if (next.position) next.position = { x: clamp(next.position.x, 0, 20000), y: clamp(next.position.y, 0, 20000) };
    if (next.size) next.size = { width: clamp(next.size.width, 120, 6000), height: clamp(next.size.height, 80, 6000) };
    return next;
  });
  return { ...graph, notes };
}

export function removeNote(graph, id) {
  const notes = (graph.notes || []).filter(note => note.id !== id);
  const next = { ...graph };
  if (notes.length) next.notes = notes; else delete next.notes;
  return next;
}

export function arrangeGraph(graph, catalog = []) {
  const rank = levels(graph);
  const tools = new Map((Array.isArray(catalog) ? catalog : Object.values(catalog)).map(t => [t.id, t]));
  // Place param nodes directly in the column preceding their earliest consumer.
  for (const node of graph.nodes) {
    if (node.kind !== "param") continue;
    const consumerRanks = graph.edges.filter(edge => edge.source === node.id).map(edge => rank.get(edge.target));
    if (consumerRanks.length) rank.set(node.id, Math.max(0, Math.min(...consumerRanks) - 1));
  }
  const columns = new Map();
  for (const node of graph.nodes) {
    const col = rank.get(node.id) ?? 0;
    if (!columns.has(col)) columns.set(col, []);
    columns.get(col).push(node);
  }
  const positions = new Map();
  const columnWidth = 348;
  for (const [col, list] of [...columns.entries()].sort((a, b) => a[0] - b[0])) {
    let cursorY = 72;
    for (const node of list) {
      const box = estimateNodeBox(node, tools.get(node.tool_id), graph.edges);
      positions.set(node.id, { x: clamp(72 + col * columnWidth, 0, 20000), y: clamp(cursorY, 0, 20000) });
      cursorY += box.height + 34;
    }
  }
  const arrangedNodes = graph.nodes.map(node => ({ ...node, position: positions.get(node.id) || node.position }));
  let result = { ...graph, nodes: arrangedNodes };
  if (Array.isArray(graph.notes) && graph.notes.length) {
    let maxY = 80;
    for (const n of arrangedNodes) {
      const box = estimateNodeBox(n, tools.get(n.tool_id), graph.edges);
      maxY = Math.max(maxY, n.position.y + box.height);
    }
    const nextNotes = [];
    for (const note of graph.notes) {
      const placed = findOpenPosition({ ...result, notes: nextNotes }, { x: 72, y: maxY + 36 }, note.size, catalog, { avoidGroups: true });
      nextNotes.push({ ...note, position: placed });
    }
    result = { ...result, notes: nextNotes };
  }
  return result;
}

export function graphIssues(graph, catalog = [], layerKinds = {}) {
  const issues = [], report = (node, message) => issues.push({ ...(node ? { node_id: node.id } : {}), message });
  const tools = new Map((Array.isArray(catalog) ? catalog : Object.values(catalog)).map(tool => [tool.id, tool]));
  const nodes = new Map(graph.nodes.map(node => [node.id, node]));
  const layerKind = id => layerKinds instanceof Map ? layerKinds.get(id) : layerKinds[id];
  const outputKind = node => node.kind === "input" ? layerKind(node.layer_id) : node.kind === "param" ? "param:" + node.value_type : resultKind(tools.get(node.tool_id),node);
  const seen = new Set();

  if (Array.isArray(graph.groups) && new Set(graph.groups.map(g => g.id)).size !== graph.groups.length) report(null, "分组 ID 重复");
  if (Array.isArray(graph.notes) && new Set(graph.notes.map(n => n.id)).size !== graph.notes.length) report(null, "备注 ID 重复");

  for (const node of graph.nodes) {
    if (!kinds.has(node.kind)) report(node, "未知节点类型");
    if (node.kind === "input" && !node.layer_id) report(node, "请选择输入图层");
    if (node.kind === "input" && node.layer_id && !layerKind(node.layer_id)) report(node, "输入图层类型未知或图层不存在");
    if (node.kind === "param") {
      if (!paramTypes.has(node.value_type)) report(node, "共享参数类型无效");
      if (node.value === undefined || node.value === null) report(node, "请填写共享参数的值");
      else if (!validParamValue(node.value_type, node.value)) report(node, "共享参数值与所选类型不匹配");
    }
    if (node.kind === "tool" && !tools.has(node.tool_id)) report(node, "未知工具");
    if (node.kind === "tool" && (!validImplementation(node) || node.implementation_id && !['python','earthengine','arcpy','qgis'].includes(node.implementation_id) && modelBrowserEngine(tools.get(node.tool_id))?.id !== node.implementation_id)) report(node, "此工具版本不支持所选执行位置");
    const ports = node.kind === "output" ? [{ name: "source", required: true }] : node.kind === "tool" ? inputPorts(tools.get(node.tool_id), node) : [];
    for (const port of ports) {
      const [slot, index] = port.name.split(':');
      const value = index === undefined ? node.parameters?.[slot] : node.parameters?.[slot]?.[Number(index)];
      const fixed = index === undefined ? value : value?.id;
      const connected = graph.edges.some(edge => edge.target === node.id && edge.target_port === port.name);
      if (connected && fixed !== undefined && fixed !== null && fixed !== "") report(node, "输入端口同时有连线和固定参数：" + port.name);
      if (port.required && !connected && (fixed === undefined || fixed === null || fixed === "")) report(node, "缺少必填输入：" + port.name);
    }
    if (node.kind === "tool" && tools.has(node.tool_id)) {
      for (const field of toolParameterFields(tools.get(node.tool_id))) {
        if (!field.paramKind) continue;
        const connected = graph.edges.some(edge => edge.target === node.id && edge.target_port === field.key);
        const fixed = node.parameters?.[field.key];
        if (connected && fixed !== undefined && fixed !== null) report(node, "参数端口同时有连线和固定参数：" + field.key);
      }
    }
  }
  for (const edge of graph.edges) {
    const source = nodes.get(edge.source), target = nodes.get(edge.target);
    if (!source || !target) { report(target, "连接引用了不存在的节点"); continue; }
    const key = JSON.stringify([edge.target, edge.target_port]);
    if (seen.has(key)) report(target, "输入端口存在重复连接：" + edge.target_port);
    seen.add(key);
    if (source.kind === "output" || target.kind === "input" || target.kind === "param") {
      report(target, "节点连接方向无效");
      continue;
    }
    if (source.kind === "param") {
      if (target.kind !== "tool") {
        report(target, "共享参数只能连接到处理工具");
        continue;
      }
      const targetTool = tools.get(target.tool_id);
      if (!targetTool) continue;
      const field = toolParameterFields(targetTool).find(item => item.key === edge.target_port && item.paramKind);
      if (!field) {
        report(target, "未知参数端口：" + edge.target_port);
      } else if (!paramTypeCompatible(source.value_type, field.paramKind)) {
        report(target, "参数类型不匹配：" + edge.target_port);
      }
      continue;
    }
    const port = target.kind === "output"
      ? (edge.target_port === "source" ? { name: "source" } : undefined)
      : inputPorts(tools.get(target.tool_id), target).find(port => port.name === edge.target_port);
    if (!port) report(target, "未知输入端口：" + edge.target_port);
    if (port?.kind && outputKind(source) && outputKind(source)!=='any' && port.kind !== outputKind(source)) report(target, "输入类型不匹配：" + edge.target_port);
  }
  try { levels(graph); } catch (error) { report(null, error.message); }
  if (!graph.nodes.some(node => node.kind === "output")) report(null, "模型缺少输出节点");
  return issues;
}

export function importGraph(source) {
  if (typeof source !== "string" || new TextEncoder().encode(source).length > limit) fail("模型文件超过 256 KiB");
  let graph;
  try { graph = JSON.parse(source); } catch { fail("模型文件不是有效 JSON"); }
  if (!plain(graph) || !own(graph, ["version", "name", "nodes", "edges", "groups", "notes"]) || graph.version !== 1 || !text(graph.name) || !graph.name.trim() || !Array.isArray(graph.nodes) || !Array.isArray(graph.edges) || graph.nodes.length > 64 || graph.edges.length > 128) fail("模型结构或大小无效");
  if (graph.groups !== undefined && (!Array.isArray(graph.groups) || graph.groups.length > 24)) fail("模型分组结构无效");
  if (graph.notes !== undefined && (!Array.isArray(graph.notes) || graph.notes.length > 32)) fail("模型备注结构无效");

  const ids = new Set(), edgeIds = new Set(), groupIds = new Set(), noteIds = new Set();
  for (const node of graph.nodes) {
    const extra = node?.kind === "input"
      ? ["layer_id"]
      : node?.kind === "param"
        ? ["value_type", "value"]
        : node?.kind === "tool"
          ? ["tool_id", "parameters", "implementation_id"]
          : [];
    const allowed = ["id", "kind", "label", "position", "collapsed", ...extra];
    if (
      !plain(node) || !own(node, allowed) || !identifier(node.id) || ids.has(node.id) || !kinds.has(node.kind) ||
      typeof node.label !== "string" || node.label.length > 200 ||
      (node.collapsed !== undefined && typeof node.collapsed !== "boolean") ||
      (node.layer_id !== undefined && node.layer_id !== null && !text(node.layer_id)) ||
      (node.tool_id !== undefined && !text(node.tool_id)) ||
      (node.parameters !== undefined && (!plain(node.parameters) || !safeJson(node.parameters)))
    ) fail("节点结构无效");
    if (node.kind === "param") {
      const vt = node.value_type === undefined ? "number" : node.value_type;
      if (!paramTypes.has(vt) || !validParamValue(vt, node.value)) fail("共享参数节点结构无效");
      node.value_type = vt;
    }
    if (node.kind === "tool" && !validImplementation(node)) fail("节点执行位置无效");
    if (node.kind === "tool" && (node.implementation_id === "" || node.implementation_id === null)) delete node.implementation_id;
    if (node.position === undefined) node.position = { x: 0, y: 0 };
    if (!validPosition(node.position)) fail("节点位置无效");
    ids.add(node.id);
  }
  for (const edge of graph.edges) {
    if (!plain(edge) || !own(edge, ["id", "source", "target", "target_port"]) || !identifier(edge.id) || edgeIds.has(edge.id) || !identifier(edge.source) || !identifier(edge.target) || !text(edge.target_port) || !ids.has(edge.source) || !ids.has(edge.target)) fail("连接结构无效");
    edgeIds.add(edge.id);
  }
  for (const group of graph.groups || []) {
    if (!plain(group) || !own(group, ["id", "title", "color", "position", "size", "note"]) || !identifier(group.id) || groupIds.has(group.id) || typeof group.title !== "string" || group.title.length > 120 || !groupColors.has(group.color) || !validPosition(group.position) || !validSize(group.size) || (group.note !== undefined && (typeof group.note !== "string" || group.note.length > 1000))) fail("分组结构无效");
    groupIds.add(group.id);
  }
  for (const note of graph.notes || []) {
    if (!plain(note) || !own(note, ["id", "title", "text", "color", "position", "size"]) || !identifier(note.id) || noteIds.has(note.id) || typeof note.title !== "string" || note.title.length > 120 || typeof note.text !== "string" || note.text.length > 2000 || !groupColors.has(note.color) || !validPosition(note.position) || !validSize(note.size)) fail("备注结构无效");
    noteIds.add(note.id);
  }
  return graph;
}

// Server/AI graphs may omit presentation positions and serialize default null/false/empty
// fields. Normalize both the saved baseline and the editable view so merely reopening a
// model does not make it dirty.
export function displayGraph(graph, catalog = []) {
  const parsed = structuredClone(graph);
  for (const node of parsed.nodes) {
    if (node.kind === 'tool' && (node.implementation_id === null || node.implementation_id === '')) delete node.implementation_id;
    if (node.collapsed === false) delete node.collapsed;
    if (node.position === undefined) node.position = { x: 0, y: 0 };
  }
  if (Array.isArray(parsed.groups) && parsed.groups.length === 0) delete parsed.groups;
  if (Array.isArray(parsed.notes) && parsed.notes.length === 0) delete parsed.notes;
  if (parsed.nodes.length > 1 && parsed.nodes.every(node => node.position.x === 0 && node.position.y === 0)) {
    try { return arrangeGraph(parsed, catalog); } catch { /* Keep invalid graphs visible for diagnosis. */ }
  }
  return parsed;
}
