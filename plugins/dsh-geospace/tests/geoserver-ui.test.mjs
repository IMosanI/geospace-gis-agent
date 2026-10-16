import test from 'node:test';
import assert from 'node:assert/strict';
import { compileComponent, domHarness, React, deferred, act } from './helpers/react-dom.mjs';
import { geoserverZip } from '../src/workbench/geoserverForm.mjs';

const Dialog = await compileComponent(new URL('../src/workbench/GeoServerDialog.tsx', import.meta.url), 'GeoServerDialog');
const connection = { id: 'gs', name: '测试服务', endpoint: 'https://maps.example.org/geoserver', user: 'publisher', connected: true };
const published = { name: 'roads', workspace: 'demo', type: 'VECTOR', enabled: true };
const receipt = { project_id: 'p', layer_id: 'wms-1', descriptor: { name: 'demo:roads' } };
function fixture(handler = () => undefined, connected = true) {
  const calls = [];
  globalThis.fetch = async (_url, options) => {
    const call = JSON.parse(options.body); calls.push(call);
    let data = await handler(call, options);
    if (data === undefined) {
      if (call.path === '/v1/projects/p/geoserver/connections') data = { connections: connected ? [connection] : [] };
      else if (call.path === '/v1/projects/p/connections') data = { connections: [{ id: 'db', name: '空间数据库', connected: true }] };
      else if (call.path.endsWith('/workspaces')) data = { workspaces: [{ name: 'demo' }] };
      else if (call.path.endsWith('/catalog')) data = { layers: [published] };
      else if (call.path.endsWith('/tables')) data = { tables: [{ schema_name: 'public', table_name: 'roads' }] };
      else throw new Error('Unexpected request: ' + call.path);
    }
    return { ok: true, json: async () => ({ data, status: 200 }) };
  };
  return calls;
}
function props(overrides = {}) { return { projectId: 'p', onClose() {}, async onImported() {}, async onConnectionChanged() {}, ...overrides }; }
function input(v, name) { return v.container.querySelector('[aria-label="' + name + '"]'); }
function button(v, text) { return [...v.container.querySelectorAll('button')].find(value => value.textContent === text); }
async function select(v, name, value) { const element = input(v, name); element.value = value; await v.event(element, new v.window.Event('change', { bubbles: true })); }

test('connection credentials have no defaults, clear after each response and never persist', async t => {
  const v = await domHarness(); t.after(() => v.cleanup()); let fail = true, changed = 0;
  const calls = fixture(call => {
    if (call.method === 'POST' && call.path === '/v1/projects/p/geoserver/connections') {
      if (fail) throw new Error('认证失败');
      return connection;
    }
  }, false);
  await v.render(React.createElement(Dialog, props({ onConnectionChanged: async () => { changed++; } })));
  for (const name of ['连接名称', 'GeoServer 地址', '用户名', '密码']) assert.equal(input(v, 'GeoServer ' + name).value, '');
  for (const [name, value] of [['连接名称', '服务'], ['GeoServer 地址', connection.endpoint], ['用户名', 'publisher'], ['密码', 'secret']]) await v.setInput(input(v, 'GeoServer ' + name), value);
  await v.submit(v.container.querySelector('form'));
  assert.match(v.container.textContent, /认证失败/); assert.equal(input(v, 'GeoServer 密码').value, '');
  assert.equal(calls.at(-1).body.password, 'secret'); assert.equal(v.window.localStorage.length, 0);
  await v.setInput(input(v, 'GeoServer 密码'), 'second-secret'); fail = false;
  await v.submit(v.container.querySelector('form')); assert.equal(changed, 1);
  await v.click(button(v, '新建连接')); assert.equal(input(v, 'GeoServer 密码').value, '');
});

test('workspace writes retain retry identity after incomplete operation and change it with input', async t => {
  const v = await domHarness(); t.after(() => v.cleanup()); let complete = false;
  const calls = fixture(call => call.method === 'POST' && call.path.endsWith('/workspaces') ? complete ? { status: 'complete', result: { workspace: 'demo', created: false } } : { status: 'incomplete' } : undefined);
  await v.render(React.createElement(Dialog, props())); await v.setInput(input(v, '新工作区名称'), 'demo');
  const form = input(v, '新工作区名称').closest('form');
  await v.submit(form); assert.match(v.container.textContent, /操作尚未完成/);
  const first = calls.filter(call => call.method === 'POST' && call.path.endsWith('/workspaces')).at(-1);
  complete = true; await v.submit(form);
  assert.equal(calls.filter(call => call.method === 'POST' && call.path.endsWith('/workspaces')).at(-1).body.request_key, first.body.request_key);
  await v.setInput(input(v, '新工作区名称'), 'another'); await v.submit(form);
  assert.notEqual(calls.filter(call => call.method === 'POST' && call.path.endsWith('/workspaces')).at(-1).body.request_key, first.body.request_key);
});

test('layer removal requires exact qualified name; WMS addition delivers the real receipt', async t => {
  const v = await domHarness(); t.after(() => v.cleanup()); const imported = [];
  const calls = fixture(call => {
    if (call.path.endsWith('/map-layers')) return receipt;
    if (call.path.endsWith('/remove-layer')) return { status: 'complete', result: { removed: true } };
  });
  await v.render(React.createElement(Dialog, props({ onImported: async value => imported.push(value) })));
  await select(v, 'GeoServer 图层', 'roads');
  await v.click(button(v, '添加 WMS 到地图')); assert.deepEqual(imported, [receipt]);
  assert.equal(calls.at(-1).body.name, 'demo:roads');
  const remove = button(v, '移除发布图层'); assert.equal(remove.disabled, true);
  await v.setInput(input(v, '移除图层确认名称'), 'roads'); await v.click(remove);
  assert.equal(calls.filter(call => call.path.endsWith('/remove-layer')).length, 0);
  await v.setInput(input(v, '移除图层确认名称'), 'demo:roads'); await v.click(remove);
  assert.deepEqual(calls.find(call => call.path.endsWith('/remove-layer')).body, { workspace: 'demo', layer_name: 'roads', confirm_name: 'demo:roads', request_key: calls.find(call => call.path.endsWith('/remove-layer')).body.request_key });
  assert.equal(v.promptCalls.length, 0);
});

test('ZIP guard rejects wrong type, empty and oversized files before publishing', async t => {
  for (const file of [undefined, { name: 'roads.shp', size: 50 }, { name: 'roads.zip', size: 0 }, { name: 'roads.zip', size: 16 * 1024 * 1024 + 1 }]) assert.throws(() => geoserverZip(file));
  assert.equal(geoserverZip({ name: 'roads.ZIP', size: 16 * 1024 * 1024 }).size, 16 * 1024 * 1024);
  const v = await domHarness(); t.after(() => v.cleanup()); const calls = fixture();
  await v.render(React.createElement(Dialog, props()));
  const upload = input(v, 'Shapefile ZIP'); Object.defineProperty(upload, 'files', { configurable: true, value: [{ name: 'roads.zip', size: 16 * 1024 * 1024 + 1 }] });
  await v.event(upload, new v.window.Event('change', { bubbles: true }));
  assert.match(v.container.textContent, /不超过 16 MiB/); assert.equal(button(v, '发布到 GeoServer').disabled, true);
  await v.submit(upload.closest('form')); assert.equal(calls.some(call => call.path.endsWith('/publish-shapefile')), false);
});

test('PostGIS publishes selected real table only after explicit credential sharing consent', async t => {
  const v = await domHarness(); t.after(() => v.cleanup());
  const calls = fixture(call => call.path.endsWith('/publish-postgis') ? { status: 'complete', result: { workspace: 'demo', layer_name: 'roads', qualified_name: 'demo:roads' } } : undefined);
  await v.render(React.createElement(Dialog, props()));
  await select(v, 'GeoServer 发布方式', 'postgis'); await select(v, '发布用 PostGIS 连接', 'db');
  await select(v, '发布用 PostGIS 空间表', JSON.stringify(['public', 'roads']));
  await v.setInput(input(v, 'GeoServer 存储名称'), 'published_roads');
  const publish = button(v, '发布到 GeoServer'); assert.equal(publish.disabled, true);
  await v.click(input(v, '同意共享数据库凭据')); assert.equal(publish.disabled, false);
  await v.submit(input(v, 'GeoServer 发布方式').closest('form'));
  const body = calls.find(call => call.path.endsWith('/publish-postgis')).body;
  assert.equal(body.share_database_credentials, true); assert.equal(body.database_connection_id, 'db');
  assert.equal(body.schema_name, 'public'); assert.equal(body.table, 'roads'); assert.equal('password' in body, false);
});

test('unmount aborts pending WMS addition and ignores its late receipt', async t => {
  const v = await domHarness(); t.after(() => v.cleanup()); const late = deferred(), imported = []; let signal;
  fixture((call, options) => { if (call.path.endsWith('/map-layers')) { signal = options.signal; return late.promise; } });
  await v.render(React.createElement(Dialog, props({ onImported: async value => imported.push(value) })));
  await select(v, 'GeoServer 图层', 'roads'); await v.click(button(v, '添加 WMS 到地图'));
  await v.render(null); assert.equal(signal.aborted, true);
  await act(async () => { late.resolve(receipt); await late.promise; }); assert.deepEqual(imported, []);
});

test('multiple workspaces require explicit selection before publishing',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());fixture(call=>call.path.endsWith('/workspaces')?{workspaces:[{name:'first'},{name:'second'}]}:undefined);
 await v.render(React.createElement(Dialog,props()));assert.equal(input(v,'GeoServer 工作区').value,'');assert.equal(button(v,'发布到 GeoServer').disabled,true);
});

test('sharing approval resets when the destination GeoServer changes',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());fixture(call=>call.path==='/v1/projects/p/geoserver/connections'?{connections:[connection,{...connection,id:'other',name:'Other service'}]}:undefined);
 await v.render(React.createElement(Dialog,props()));await select(v,'GeoServer 发布方式','postgis');await select(v,'发布用 PostGIS 连接','db');await v.click(input(v,'同意共享数据库凭据'));assert.equal(input(v,'同意共享数据库凭据').checked,true);
 await select(v,'GeoServer 连接','other');assert.equal(input(v,'同意共享数据库凭据').checked,false);
});
