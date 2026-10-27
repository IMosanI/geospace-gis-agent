import test from 'node:test';
import assert from 'node:assert/strict';
import { compileComponent, domHarness, React, act } from './helpers/react-dom.mjs';
import { executeVector } from '../src/processing/vector.mjs';
const stub = { name: 'worker-for-ui', setup(build) { build.onResolve({ filter: /^geospace-(browser|wasm)-worker$/ }, () => ({ path: 'worker', namespace: 'test-worker' })); build.onLoad({ filter: /.*/, namespace: 'test-worker' }, () => ({ contents: 'export default "test worker"', loader: 'js' })); } };
const Component = await compileComponent(new URL('../src/workbench/BrowserAnalysis.tsx', import.meta.url), 'BrowserAnalysis', [stub]);
const tool = { id: 'vector.query', version: '2.1.0' }, input = { source: { kind: 'dataset', id: 'd' } };
const project = { id: 'p', layers: [{ id: 'l', resource: { kind: 'dataset', id: 'd', version: 'v' } }] };
const contents = { l: { kind: 'vector', descriptor: { feature_count: 1 }, geojson: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [114, 22] }, properties: { n: 0 } }] } } };
async function environment(t, paused = false) {
  const view = await domHarness(), old = { Worker: globalThis.Worker, create: URL.createObjectURL, revoke: URL.revokeObjectURL };
  const workers = [], busy = [], accepted = [];
  class Worker { constructor() { workers.push(this); } postMessage(payload) { this.payload = payload; if (!paused) this.onmessage({ data: { result: executeVector(payload) } }); } terminate() { this.terminated = true; } }
  globalThis.Worker = Worker; URL.createObjectURL = () => 'blob:test'; URL.revokeObjectURL = () => {};
  t.after(async () => { await view.cleanup(); globalThis.Worker = old.Worker; URL.createObjectURL = old.create; URL.revokeObjectURL = old.revoke; });
  const props = { tool, input, project, contents, name: '查询结果', validation: '', onBusy: value => busy.push(value), onAccepted: () => accepted.push(true) };
  await view.render(React.createElement(Component, props));
  return { view, props, workers, busy, accepted, button: text => [...view.container.querySelectorAll('button')].find(x => x.textContent === text) };
}
test('browser computes without HTTP then saves through the dedicated route, retrying the same receipt key', async t => {
  const e = await environment(t), calls = []; let fail = true;
  globalThis.fetch = async (_url, options) => { calls.push(JSON.parse(options.body)); if (fail) throw new Error('offline'); return { ok: true, json: async () => ({ data: { status: 'succeeded' } }) }; };
  await e.view.click(e.button('运行分析'));
  assert.equal(calls.length, 0); assert.match(e.view.container.textContent, /1 个要素/); assert.equal(e.workers[0].terminated, true);
  await e.view.click(e.button('保存到工程')); assert.match(e.view.container.textContent, /计算结果仍可下载/);
  const firstKey = calls[0].body.request.request_key; fail = false;
  await e.view.click(e.button('保存到工程'));
  assert.equal(calls[1].path, '/v1/projects/p/browser-results'); assert.equal(calls[1].body.request.request_key, firstKey);
  assert.equal(e.accepted.length, 1); assert.equal(e.button('已保存').disabled, true);
});
test('cancelled and unmounted CPU workers cannot publish late results', async t => {
  const e = await environment(t, true);
  await e.view.click(e.button('运行分析')); assert.equal(e.busy.at(-1), true);
  await e.view.click(e.button('取消计算')); assert.equal(e.workers[0].terminated, true); assert.match(e.view.container.textContent, /计算已取消/);
  await e.view.click(e.button('运行分析')); const last = e.workers[1];
  await e.view.render(null); assert.equal(last.terminated, true);
  await act(async () => last.onmessage({ data: { result: executeVector(last.payload) } }));
  assert.equal(e.accepted.length, 0);
});
test('source changes or a project switch discard pending computation and temporary output', async t => {
  const e = await environment(t, true);
  await e.view.click(e.button('运行分析')); const worker = e.workers[0];
  await e.view.render(React.createElement(Component, { ...e.props, project: { ...project, id: 'other' } }));
  assert.equal(worker.terminated, true);
  await act(async () => worker.onmessage({ data: { result: executeVector(worker.payload) } }));
  assert.equal(e.button('保存到工程'), undefined); assert.equal(e.accepted.length, 0);
});
test('completed result survives unrelated project updates and retains saved status', async t => {
  const e = await environment(t);
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ data: {} }) });
  await e.view.click(e.button('运行分析')); await e.view.click(e.button('保存到工程'));
  await e.view.render(React.createElement(Component, { ...e.props, project: { ...project, revision: 3, layers: [...project.layers, { id: 'output', resource: { kind: 'artifact', id: 'a', version: 'v' } }] } }));
  assert.ok(e.button('已保存')); assert.equal(e.workers.length, 1);
});
