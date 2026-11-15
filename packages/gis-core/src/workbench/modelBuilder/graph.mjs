import {inputPorts} from './referencePorts.mjs';
import {browserContracts, contractFor} from '../../processing/contract.mjs';
export const modelBrowserEngine = tool => tool && typeof tool.version === 'string' ? contractFor(tool) : undefined;
const validImplementation = node => node.implementation_id == null || node.implementation_id === '' || node.implementation_id === 'qgis' && node.tool_id === 'vector.buffer' || node.implementation_id === 'arcpy' && ['vector.buffer','vector.intersection','raster.stats','raster.reproject'].includes(node.tool_id) || node.implementation_id === 'python' || node.implementation_id === 'earthengine' && node.tool_id === 'earthengine.ndvi' || browserContracts.some(engine => engine.id === node.implementation_id && Object.hasOwn(engine.tools, node.tool_id));
const limit = 256 * 1024;
const identifier = value => typeof value === "string" && /^[A-Za-z0-9-]{1,48}$/.test(value);
const kinds = new Set(["input", "tool", "output"]);
const uuid = () => globalThis.crypto.randomUUID();
const fail = message => { throw new Error(message); };
const text = (value, max = 200) => typeof value === "string" && value.length > 0 && value.length <= max;
const own = (object, keys) => Object.keys(object).every(key => keys.includes(key));
const plain = value => value !== null && typeof value === "object" && !Array.isArray(value);
function safeJson(value, depth = 0) {
  if (depth > 32) return false;
  if (value === null || typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (Array.isArray(value)) return value.every(item => safeJson(item, depth + 1));
  return plain(value) && Object.entries(value).every(([key, item]) => !["__proto__", "constructor", "prototype"].includes(key) && safeJson(item, depth + 1));
}
export function emptyGraph(name = "新建模型") { return { version: 1, name, nodes: [], edges: [] }; }
export function addNode(graph, kind, tool) {
  if (graph.nodes.length >= 64) fail("节点数量不能超过 64");
  if (!kinds.has(kind)) fail("未知节点类型");
  const node = { id: uuid(), kind, label: tool?.name || ({ input: "输入图层", tool: "工具", output: "输出" })[kind], position: { x: 80 + graph.nodes.length * 40, y: 100 } };
  if (kind === "tool") { node.tool_id = tool?.id || ""; node.parameters = {}; }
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
  if (from.kind === "output" || to.kind === "input") fail("节点连接方向无效");
  if (!text(port) || (to.kind === "output" && port !== "source")) fail("输入端口无效");
  const result = { ...graph, edges: [...graph.edges.filter(edge => edge.target !== target || edge.target_port !== port), { id: uuid(), source, target, target_port: port }] };
  if (result.edges.length > 128) fail("连接数量不能超过 128");
  levels(result);
  return result;
}
export function removeNode(graph, id) {
  return { ...graph, nodes: graph.nodes.filter(node => node.id !== id), edges: graph.edges.filter(edge => edge.source !== id && edge.target !== id) };
}
export function arrangeGraph(graph) {
  const rank = levels(graph), rows = new Map();
  return { ...graph, nodes: graph.nodes.map(node => {
    const column = rank.get(node.id), row = rows.get(column) || 0;
    rows.set(column, row + 1);
    return { ...node, position: { x: 80 + column * 280, y: 80 + row * 180 } };
  }) };
}
export function graphIssues(graph, catalog = [], layerKinds = {}) {
  const issues = [], report = (node, message) => issues.push({ ...(node ? { node_id: node.id } : {}), message });
  const tools = new Map((Array.isArray(catalog) ? catalog : Object.values(catalog)).map(tool => [tool.id, tool]));
  const nodes = new Map(graph.nodes.map(node => [node.id, node]));
  const layerKind = id => layerKinds instanceof Map ? layerKinds.get(id) : layerKinds[id];
  const outputKind = node => node.kind === "input" ? layerKind(node.layer_id) : tools.get(node.tool_id)?.output_type;
  const seen = new Set();
  for (const node of graph.nodes) {
    if (!kinds.has(node.kind)) report(node, "未知节点类型");
    if (node.kind === "input" && !node.layer_id) report(node, "请选择输入图层");
    if (node.kind === "input" && node.layer_id && !layerKind(node.layer_id)) report(node, "输入图层类型未知或图层不存在");
    if (node.kind === "tool" && !tools.has(node.tool_id)) report(node, "未知工具");
    if (node.kind === "tool" && (!validImplementation(node) || node.implementation_id && !['python','earthengine','arcpy','qgis'].includes(node.implementation_id) && modelBrowserEngine(tools.get(node.tool_id))?.id !== node.implementation_id)) report(node, "此工具版本不支持所选执行位置");
    const ports = node.kind === "output" ? [{ name: "source", required: true }] : node.kind === "tool" ? inputPorts(tools.get(node.tool_id),node) : [];
    for (const port of ports) {
      const [slot,index]=port.name.split(':'); const value=index===undefined?node.parameters?.[slot]:node.parameters?.[slot]?.[Number(index)]; const fixed=index===undefined?value:value?.id;
      const connected = graph.edges.some(edge => edge.target === node.id && edge.target_port === port.name);
      if (connected && fixed !== undefined && fixed !== null && fixed !== "") report(node, "输入端口同时有连线和固定参数：" + port.name);
      if (port.required && !graph.edges.some(edge => edge.target === node.id && edge.target_port === port.name) && (fixed === undefined || fixed === null || fixed === "")) report(node, "缺少必填输入：" + port.name);
    }
  }
  for (const edge of graph.edges) {
    const source = nodes.get(edge.source), target = nodes.get(edge.target);
    if (!source || !target) { report(target, "连接引用了不存在的节点"); continue; }
    const key = JSON.stringify([edge.target, edge.target_port]);
    if (seen.has(key)) report(target, "输入端口存在重复连接：" + edge.target_port);
    seen.add(key);
    const port = target.kind === "output" ? (edge.target_port === "source" ? { name: "source" } : undefined) : inputPorts(tools.get(target.tool_id),target).find(port => port.name === edge.target_port);
    if (source.kind === "output" || target.kind === "input") report(target, "节点连接方向无效");
    if (!port) report(target, "未知输入端口：" + edge.target_port);
    if (port?.kind && outputKind(source) && port.kind !== outputKind(source)) report(target, "输入类型不匹配：" + edge.target_port);
  }
  try { levels(graph); } catch (error) { report(null, error.message); }
  if (!graph.nodes.some(node => node.kind === "output")) report(null, "模型缺少输出节点");
  return issues;
}
export function importGraph(source) {
  if (typeof source !== "string" || new TextEncoder().encode(source).length > limit) fail("模型文件超过 256 KiB");
  let graph;
  try { graph = JSON.parse(source); } catch { fail("模型文件不是有效 JSON"); }
  if (!plain(graph) || !own(graph, ["version", "name", "nodes", "edges"]) || graph.version !== 1 || !text(graph.name) || !graph.name.trim() || !Array.isArray(graph.nodes) || !Array.isArray(graph.edges) || graph.nodes.length > 64 || graph.edges.length > 128) fail("模型结构或大小无效");
  const ids = new Set(), edgeIds = new Set();
  for (const node of graph.nodes) {
    const allowed = ["id", "kind", "label", "position", ...(node?.kind === "input" ? ["layer_id"] : node?.kind === "tool" ? ["tool_id", "parameters", "implementation_id"] : [])];
    if (!plain(node) || !own(node, allowed) || !identifier(node.id) || ids.has(node.id) || !kinds.has(node.kind) || typeof node.label !== "string" || node.label.length > 200 || (node.layer_id !== undefined && node.layer_id !== null && !text(node.layer_id)) || (node.tool_id !== undefined && !text(node.tool_id)) || (node.parameters !== undefined && (!plain(node.parameters) || !safeJson(node.parameters)))) fail("节点结构无效");
    if (node.kind === "tool" && !validImplementation(node)) fail("节点执行位置无效");
    if (node.kind === "tool" && (node.implementation_id === "" || node.implementation_id === null)) delete node.implementation_id;
    if (node.position === undefined) node.position = { x: 0, y: 0 };
    if (!plain(node.position) || !own(node.position, ["x", "y"]) || !Number.isFinite(node.position.x) || !Number.isFinite(node.position.y) || node.position.x < 0 || node.position.y < 0 || node.position.x > 20000 || node.position.y > 20000) fail("节点位置无效");
    ids.add(node.id);
  }
  for (const edge of graph.edges) {
    if (!plain(edge) || !own(edge, ["id", "source", "target", "target_port"]) || !identifier(edge.id) || edgeIds.has(edge.id) || !identifier(edge.source) || !identifier(edge.target) || !text(edge.target_port) || !ids.has(edge.source) || !ids.has(edge.target)) fail("连接结构无效");
    edgeIds.add(edge.id);
  }
  return graph;
}

// Server/AI graphs may omit presentation positions and serialize default null
// implementations. Normalize both the saved baseline and the editable view so
// merely reopening a model does not make it dirty.
export function displayGraph(graph) {
  const parsed = structuredClone(graph);
  for (const node of parsed.nodes) {
    if (node.kind === 'tool' && (node.implementation_id === null || node.implementation_id === '')) delete node.implementation_id;
    if (node.position === undefined) node.position = {x: 0, y: 0};
  }
  if (parsed.nodes.length > 1 && parsed.nodes.every(node => node.position.x === 0 && node.position.y === 0)) {
    try { return arrangeGraph(parsed); } catch { /* Keep invalid graphs visible for diagnosis. */ }
  }
  return parsed;
}
