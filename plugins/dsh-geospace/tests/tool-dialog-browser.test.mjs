import test from 'node:test';
import assert from 'node:assert/strict';
import { compileComponent, domHarness, React } from './helpers/react-dom.mjs';
const Dialog = await compileComponent(new URL('../src/workbench/ToolDialog.tsx', import.meta.url), 'ToolDialog');
const ref = { type: 'object', properties: { kind: { enum: ['dataset', 'artifact'] }, id: { type: 'string' } } };
const point = { id: 'p', name: '学校', resource: { kind: 'dataset', id: 'points', version: 'v' } }, mask = { id: 'm', name: '区域', resource: { kind: 'artifact', id: 'mask', version: 'v' } };
const project = { id: 'project', layers: [point, mask] };
const contents = { p: { kind: 'vector', descriptor: { feature_count: 1, geometry_types: ['Point'] } }, m: { kind: 'vector', descriptor: { feature_count: 1, geometry_types: ['Polygon'] } } };
test('unified dialog prefers browser and filters clip masks to actual polygon layers', async t => {
  const view = await domHarness(); t.after(() => view.cleanup());
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ data: { implementations: [{ id: 'python', tool_id: 'vector.intersection', available: true }] } }) });
  await view.render(React.createElement(Dialog, { tool: { id: 'vector.intersection', version: '2.0.0', name: '区域裁剪', description: '', input_schema: { required: ['left', 'right'], properties: { left: ref, right: ref } } }, project, contents, initialLayerId: 'p', offset: 0, onClose: () => {}, onAccepted: () => {} }));
  assert.equal(view.container.querySelector('[aria-label="执行引擎"]').value, 'browser-jsts');
  const selects = view.container.querySelectorAll('.gs-tool-fields select');
  assert.equal(selects[1].value, 'points'); assert.equal(selects[2].value, 'mask');
  assert.deepEqual([...selects[2].options].map(x => x.textContent), ['选择图层', '区域']);
  assert.equal(view.container.querySelector('.gs-tool').style.height, '620px');
  assert.match(view.container.textContent, /保存到工程需要 GIS 服务/);
});
