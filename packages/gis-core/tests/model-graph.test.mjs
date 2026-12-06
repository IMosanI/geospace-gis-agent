import test from "node:test";
import assert from "node:assert/strict";
import { emptyGraph, addNode, connectNodes, removeNode, arrangeGraph, graphIssues, importGraph, displayGraph, extractParamNode, duplicateNodes, addGroup, updateGroup, removeGroup, wrapNodesInGroup, addNote, updateNote, removeNote } from "../src/workbench/modelBuilder/graph.mjs";
const catalog = [{ id: "buffer", name: "缓冲", ports: [{ name: "source", kind: "vector", required: true }], output_type: "vector" }];
function fixture() {
  let graph = addNode(emptyGraph(), "input");
  graph = addNode(graph, "tool", catalog[0]);
  graph = addNode(graph, "output");
  graph.nodes[0].layer_id = "layer";
  return graph;
}
test("连接替换、删除与布局保持原图不变", () => {
  const original = fixture(), [input, tool, output] = original.nodes;
  let graph = connectNodes(original, input.id, tool.id, "source");
  graph = connectNodes(graph, input.id, tool.id, "source");
  assert.equal(graph.edges.length, 1);
  assert.equal(original.edges.length, 0);
  graph = connectNodes(graph, tool.id, output.id, "source");
  const arranged = arrangeGraph(graph);
  assert.ok(arranged.nodes[0].position.x < arranged.nodes[1].position.x);
  assert.ok(arranged.nodes[1].position.x < arranged.nodes[2].position.x);
  assert.equal(removeNode(graph, tool.id).edges.length, 0);
  assert.deepEqual(graphIssues(graph, catalog, { layer: "vector" }), []);
});
test("阻止循环、自连、缺失节点与错误方向", () => {
  let graph = addNode(fixture(), "tool", catalog[0]);
  const [input, first, output, second] = graph.nodes;
  graph = connectNodes(graph, first.id, second.id, "source");
  assert.throws(() => connectNodes(graph, second.id, first.id, "source"), /循环/);
  assert.throws(() => connectNodes(graph, first.id, first.id, "source"), /自身/);
  assert.throws(() => connectNodes(graph, "missing", first.id, "source"), /不存在/);
  assert.throws(() => connectNodes(graph, output.id, input.id, "source"), /方向/);
});
test("报告缺失输入、未知图层类型、类型错误、重复端口和循环", () => {
  let graph = fixture();
  const [input, tool] = graph.nodes;
  assert.ok(graphIssues(graph, catalog).some(issue => issue.message.includes("类型未知")));
  assert.ok(graphIssues(graph, catalog).some(issue => issue.message.includes("必填")));
  graph = connectNodes(graph, input.id, tool.id, "source");
  assert.ok(graphIssues(graph, catalog, { layer: "raster" }).some(issue => issue.message.includes("不匹配")));
  graph.edges.push({ ...graph.edges[0], id: "duplicate" });
  assert.ok(graphIssues(graph, catalog).some(issue => issue.message.includes("重复")));
  graph.edges.push({ id: "cycle", source: tool.id, target: tool.id, target_port: "source" });
  assert.ok(graphIssues(graph, catalog).some(issue => issue.message.includes("循环")));
  assert.throws(() => arrangeGraph(graph), /循环/);
});
test("参数可满足必填端口，未知工具与端口可诊断", () => {
  const graph = fixture();
  graph.nodes[1].parameters = { source: "dataset" };
  assert.ok(!graphIssues(graph, catalog).some(issue => issue.node_id === graph.nodes[1].id && issue.message.includes("必填")));
  graph.edges.push({ id: "unknown", source: graph.nodes[0].id, target: graph.nodes[1].id, target_port: "bad" });
  assert.ok(graphIssues(graph, catalog).some(issue => issue.message.includes("未知输入端口")));
  assert.ok(graphIssues(graph, []).some(issue => issue.message.includes("未知工具")));
});
test("导入保留参数并拒绝危险或过大结构", () => {
  const graph = fixture();
  graph.nodes[1].parameters = { distance: 0, nested: { values: [false, null, 2] } };
  assert.deepEqual(importGraph(JSON.stringify(graph)), graph);
  assert.throws(() => importGraph(" ".repeat(262145)), /256/);
  assert.throws(() => importGraph(JSON.stringify({ ...graph, unknown: 1 })), /结构/);
  assert.throws(() => importGraph(JSON.stringify({ ...graph, nodes: Array(65).fill(graph.nodes[0]) })), /结构/);
  graph.nodes[0].position.x = Infinity;
  assert.throws(() => importGraph(JSON.stringify(graph)), /节点/);
  graph.nodes[0].position.x = 0;
  graph.nodes[1].parameters = JSON.parse("{\"__proto__\":{\"polluted\":true}}");
  assert.throws(() => importGraph(JSON.stringify(graph)), /节点/);
});

test("协议限制节点类型字段、标识符、坐标和名称，并规范化默认位置", () => {
  const original = fixture();
  const check = mutate => { const graph = structuredClone(original); mutate(graph); assert.throws(() => importGraph(JSON.stringify(graph))); };
  check(graph => { graph.name = "   "; });
  check(graph => { graph.nodes[0].id = "bad_id"; });
  check(graph => { graph.nodes[0].id = "a".repeat(49); });
  check(graph => { graph.nodes[0].position.x = -1; });
  check(graph => { graph.nodes[0].position.y = 20001; });
  check(graph => { graph.nodes[0].parameters = {}; });
  check(graph => { graph.nodes[1].layer_id = "layer"; });
  check(graph => { graph.nodes[2].tool_id = "buffer"; });
  const graph = structuredClone(original);
  graph.nodes[0].layer_id = null;
  graph.nodes[0].label = "";
  delete graph.nodes[0].position;
  assert.deepEqual(importGraph(JSON.stringify(graph)).nodes[0].position, { x: 0, y: 0 });
  const connected = connectNodes(original, original.nodes[0].id, original.nodes[1].id, "source");
  connected.edges[0].id = "bad_edge";
  assert.throws(() => importGraph(JSON.stringify(connected)), /连接/);
});
test("节点与边数量上限，以及固定参数和连线冲突", () => {
  let graph = fixture();
  while (graph.nodes.length < 64) graph = addNode(graph, "input");
  assert.throws(() => addNode(graph, "output"), /64/);
  graph = fixture();
  const [input, tool] = graph.nodes;
  graph.nodes[1].parameters = { source: "layer" };
  graph = connectNodes(graph, input.id, tool.id, "source");
  assert.ok(graphIssues(graph, catalog, { layer: "vector" }).some(issue => issue.message.includes("同时")));
  graph.edges = Array.from({ length: 128 }, (_, index) => ({ id: "edge-" + index, source: input.id, target: tool.id, target_port: "port-" + index }));
  assert.throws(() => connectNodes(graph, input.id, tool.id, "extra"), /128/);
  assert.equal(connectNodes(graph, input.id, tool.id, "port-0").edges.length, 128);
});

test("共享参数节点支持一对多连接、类型校验与一键提取", () => {
  const richCatalog = [{
    id: "vector.buffer",
    name: "缓冲",
    ports: [{ name: "source", kind: "vector", required: true }],
    output_type: "vector",
    input_schema: { properties: { source: { type: "object" }, distance: { type: "number" }, count: { type: "integer" }, unit: { type: "string" } }, required: ["distance"] },
  }];
  let graph = addNode(emptyGraph(), "input", { layer_id: "layer", label: "点" });
  graph = addNode(graph, "tool", richCatalog[0]);
  graph = addNode(graph, "output");
  const [input, tool, output] = graph.nodes;
  tool.parameters = { distance: 250, unit: "m" };
  graph = connectNodes(graph, input.id, tool.id, "source");
  graph = connectNodes(graph, tool.id, output.id, "source");

  const extracted = extractParamNode(graph, tool.id, { key: "distance", label: "缓冲距离", paramKind: "number", resolved: {} }, 250);
  graph = extracted.graph;
  assert.equal(extracted.node.kind, "param");
  assert.equal(extracted.node.value, 250);
  assert.equal(graph.nodes.find(n => n.id === tool.id).parameters.distance, undefined);
  assert.deepEqual(graphIssues(graph, richCatalog, { layer: "vector" }), []);

  // Type mismatch: float/number param cannot feed strict integer port
  const badGraph = connectNodes(graph, extracted.node.id, tool.id, "count");
  assert.ok(graphIssues(badGraph, richCatalog, { layer: "vector" }).some(i => i.message.includes("参数类型不匹配")));

  // Integer param CAN feed number port
  const intGraph = structuredClone(graph);
  intGraph.nodes.find(n => n.id === extracted.node.id).value_type = "integer";
  assert.deepEqual(graphIssues(intGraph, richCatalog, { layer: "vector" }), []);

  // Conflict when fixed param also set
  const conflict = structuredClone(graph);
  conflict.nodes.find(n => n.id === tool.id).parameters.distance = 99;
  assert.ok(graphIssues(conflict, richCatalog, { layer: "vector" }).some(i => i.message.includes("同时有连线和固定参数")));

  // Param cannot connect to output
  assert.throws(() => connectNodes(graph, extracted.node.id, output.id, "source"), /处理工具/);
});

test("分组框、备注卡片、复制与归一化严格校验且向后兼容", () => {
  let graph = fixture();
  const [input, tool, output] = graph.nodes;
  graph = connectNodes(graph, input.id, tool.id, "source");
  graph = connectNodes(graph, tool.id, output.id, "source");
  graph = wrapNodesInGroup(graph, [input.id, tool.id], catalog, "预处理");
  assert.equal(graph.groups.length, 1);
  graph = updateGroup(graph, graph.groups[0].id, { color: "emerald", title: "空间预处理" });
  graph = addNote(graph, { title: "备注", text: "测试说明", color: "amber" });
  graph = updateNote(graph, graph.notes[0].id, { text: "更新后的说明" });
  graph.nodes[1].collapsed = true;

  const roundtrip = importGraph(JSON.stringify(graph));
  assert.equal(roundtrip.groups[0].title, "空间预处理");
  assert.equal(roundtrip.notes[0].text, "更新后的说明");
  assert.equal(roundtrip.nodes[1].collapsed, true);

  // Invalid group color & oversized note rejected
  const badColor = structuredClone(graph);
  badColor.groups[0].color = "neon";
  assert.throws(() => importGraph(JSON.stringify(badColor)), /分组/);

  // Duplicate preserves internal edges
  const dup = duplicateNodes(graph, [input.id, tool.id]);
  assert.equal(dup.createdIds.length, 2);
  assert.equal(dup.graph.edges.length, graph.edges.length + 1);

  // Canonical displayGraph strips empty groups/notes and false collapsed
  const normalized = displayGraph({ ...removeNote(removeGroup(graph, graph.groups[0].id), graph.notes[0].id), groups: [], notes: [], nodes: graph.nodes.map(n => ({ ...n, collapsed: false })) });
  assert.equal(Object.hasOwn(normalized, "groups"), false);
  assert.equal(Object.hasOwn(normalized, "notes"), false);
  assert.equal(normalized.nodes.every(n => !Object.hasOwn(n, "collapsed")), true);
});
