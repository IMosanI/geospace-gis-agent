import test from 'node:test';
import assert from 'node:assert/strict';
import { act, compileComponent, deferred, domHarness, React } from './helpers/react-dom.mjs';
import { createProjectPackageUpload, MAX_PROJECT_PACKAGE_BYTES, projectPackageFilename, researchInputDigest } from '../src/workbench/projectPackage.mjs';

const Dialog = await compileComponent(new URL('../src/workbench/ProjectPackageDialog.tsx', import.meta.url), 'ProjectPackageDialog');
const receipt = { project: { id: 'new', name: '恢复工程' }, summary: { layers: 3, resources: 2 }, reused: false };
const response = (data = receipt, ok = true) => ({ ok, json: async () => data });
async function selectFile(view, file) {
  const input = view.container.querySelector('[aria-label="工程包文件"]');
  Object.defineProperty(input, 'files', { configurable: true, value: file ? [file] : [] });
  await view.event(input, new view.window.Event('change', { bubbles: true }));
}
async function openImport(t, onImported = () => {}, onClose = () => {}) {
  const view = await domHarness(); t.after(() => view.cleanup());
  await view.render(React.createElement(Dialog, { mode: 'import', onImported, onClose }));
  return view;
}

test('upload sends the File directly, uses encoded names, and preserves failed retry keys', async t => {
  const originalFetch = globalThis.fetch; t.after(() => { globalThis.fetch = originalFetch; });
  const file = new File(['zip'], '工程.geospace.zip');
  file.arrayBuffer = () => { throw new Error('must not buffer'); };
  const calls = []; let failure = true;
  globalThis.fetch = async (url, options) => { calls.push({ url, ...options }); return failure ? response({ detail: '包损坏' }, false) : response(); };
  const upload = createProjectPackageUpload(), signal = new AbortController().signal;
  await assert.rejects(upload(file, '  香港 / 城市  ', signal), /包损坏/);
  assert.equal(calls[0].body, file); assert.equal(calls[0].signal, signal);
  assert.equal(calls[0].method, 'POST'); assert.equal(calls[0].headers['content-type'], 'application/zip');
  assert.equal(calls[0].url, '/api/geospace/project-package?name=' + encodeURIComponent('香港 / 城市'));
  assert.match(calls[0].headers['x-geospace-request-key'], /^[0-9a-f-]{36}$/);
  failure = false;
  assert.deepEqual(await upload(file, '香港 / 城市', signal), receipt);
  assert.equal(calls[1].headers['x-geospace-request-key'], calls[0].headers['x-geospace-request-key']);
  await upload(file, '另一工程', signal);
  assert.notEqual(calls[2].headers['x-geospace-request-key'], calls[1].headers['x-geospace-request-key']);
  await upload(new File(['other'], '工程.geospace.zip'), '', signal);
  assert.notEqual(calls[3].headers['x-geospace-request-key'], calls[2].headers['x-geospace-request-key']);
  assert.equal(calls[3].url, '/api/geospace/project-package');
});

test('file selection validates extension and 2 GiB limit without sending an upload', async t => {
  const view = await openImport(t); let requests = 0;
  globalThis.fetch = async () => { requests++; return response(); };
  assert.equal(view.container.querySelector('input[type="file"]').accept, '.geospace.zip,.zip,.qgz,.qgs,.aprx,.mapx,.json');
  await selectFile(view, new File(['x'], 'bad.txt'));
  assert.match(view.container.querySelector('[role="alert"]').textContent, /请选择/);
  const huge = new File(['zip'], 'huge.zip'); Object.defineProperty(huge, 'size', { value: MAX_PROJECT_PACKAGE_BYTES + 1 });
  await selectFile(view, huge); assert.match(view.container.textContent, /不能超过 2 GiB/);
  await view.submit(view.container.querySelector('form')); assert.equal(requests, 0);
  const exact = new File(['zip'], 'exact.ZIP'); Object.defineProperty(exact, 'size', { value: MAX_PROJECT_PACKAGE_BYTES });
  await selectFile(view, exact); assert.equal(view.container.querySelector('button[type="submit"]').disabled, false);
});

test('UI retains failed input and retry key, invokes import callback, and displays resource counts', async t => {
  const imported = [], calls = [], view = await openImport(t, async value => { imported.push(value); }); let fail = true;
  globalThis.fetch = async (_url, options) => { calls.push(options); if (fail) throw new Error('网络中断'); return response(); };
  const file = new File(['zip'], 'data.zip'); await selectFile(view, file);
  await view.setInput(view.container.querySelector('[aria-label="新工程名称"]'), '自定义工程');
  await view.submit(view.container.querySelector('form'));
  assert.match(view.container.querySelector('[role="alert"]').textContent, /网络中断/);
  assert.equal(view.container.querySelector('[aria-label="新工程名称"]').value, '自定义工程');
  fail = false; await view.submit(view.container.querySelector('form'));
  assert.equal(calls[0].body, file); assert.equal(calls[1].headers['x-geospace-request-key'], calls[0].headers['x-geospace-request-key']);
  assert.deepEqual(imported, [receipt]); assert.match(view.container.textContent, /3 个图层、2 份资源/);
  assert.equal(view.container.querySelector('button[type="submit"]').disabled, true);
  assert.match(view.container.textContent, /不覆盖当前工程/);
  assert.match(view.container.textContent, /不包含会话、历史任务、模型和连接密码/);
  assert.match(view.container.textContent, /工作目录文件、历史版本与回收站仅保留在原工程/);
});

test('changed file or name starts a new UI request identity, including changes back before retry', async t => {
  const view = await openImport(t), keys = [];
  globalThis.fetch = async (_url, options) => { keys.push(options.headers['x-geospace-request-key']); throw new Error('retry'); };
  const file = new File(['zip'], 'data.zip'); await selectFile(view, file);
  await view.submit(view.container.querySelector('form'));
  const name = view.container.querySelector('[aria-label="新工程名称"]');
  await view.setInput(name, 'changed'); await view.setInput(name, '');
  await view.submit(view.container.querySelector('form')); assert.notEqual(keys[0], keys[1]);
  await selectFile(view, new File(['zip'], 'other.zip')); await selectFile(view, file);
  await view.submit(view.container.querySelector('form')); assert.notEqual(keys[1], keys[2]);
});

test('cancel aborts upload, ignores late response and allows retry with the same key', async t => {
  const imported = [], pending = deferred(), calls = [], view = await openImport(t, value => imported.push(value));
  globalThis.fetch = async (_url, options) => { calls.push(options); return calls.length === 1 ? pending.promise : response(); };
  await selectFile(view, new File(['zip'], 'data.zip')); await view.submit(view.container.querySelector('form'));
  await view.submit(view.container.querySelector('form')); assert.equal(calls.length, 1);
  assert.equal(view.container.querySelector('[aria-label="新工程名称"]').disabled, true);
  await view.click([...view.container.querySelectorAll('button')].find(button => button.textContent === '取消上传'));
  assert.equal(calls[0].signal.aborted, true); assert.match(view.container.textContent, /已停止上传或等待，可重试/);
  await act(async () => { pending.resolve(response()); await pending.promise; }); assert.deepEqual(imported, []);
  await view.submit(view.container.querySelector('form')); assert.deepEqual(imported, [receipt]);
  assert.equal(calls[0].headers['x-geospace-request-key'], calls[1].headers['x-geospace-request-key']);
});

test('closing and unmounting abort pending uploads and do not publish a late import', async t => {
  const pending = deferred(), imported = [], closed = [], view = await openImport(t, value => imported.push(value), () => closed.push(true)); let signal;
  globalThis.fetch = async (_url, options) => { signal = options.signal; return pending.promise; };
  await selectFile(view, new File(['zip'], 'data.zip')); await view.submit(view.container.querySelector('form'));
  await view.click(view.container.querySelector('[aria-label="关闭工程包窗口"]'));
  assert.equal(signal.aborted, true); assert.deepEqual(closed, [true]);
  await view.render(null);
  await act(async () => { pending.resolve(response()); await pending.promise; }); assert.deepEqual(imported, []);
});

test('unmount alone aborts while waiting for the server', async t => {
  const pending = deferred(), view = await openImport(t); let signal;
  globalThis.fetch = async (_url, options) => { signal = options.signal; return pending.promise; };
  await selectFile(view, new File(['zip'], 'data.zip')); await view.submit(view.container.querySelector('form'));
  await view.render(null); assert.equal(signal.aborted, true);
  await act(async () => { pending.resolve(response()); await pending.promise; });
});

test('export uses a native encoded download URL and only claims browser handoff', async t => {
  const view = await domHarness(); t.after(() => view.cleanup()); let requests = 0;
  const downloads=[],nativeClick=view.window.HTMLAnchorElement.prototype.click;view.window.HTMLAnchorElement.prototype.click=function(){if(this.isConnected)return nativeClick.call(this);downloads.push({href:this.getAttribute('href'),name:this.download});};
  globalThis.fetch = async () => { requests++; throw new Error('must not fetch or buffer export'); };
  await view.render(React.createElement(Dialog, { mode: 'export', project: { id: 'p /&', name: '../工程:*' }, onImported: () => {}, onClose: () => {} }));
  const anchor = view.container.querySelector('a[download]');
  assert.equal(anchor.getAttribute('href'), '/api/geospace/project-package?project_id=' + encodeURIComponent('p /&'));
  assert.equal(anchor.download, '.._工程__.geospace.zip');
  const preventNavigation=event=>event.preventDefault();anchor.addEventListener('click',preventNavigation); await view.click(anchor);
  assert.match(view.container.querySelector('[role="status"]').textContent, /已交给浏览器下载列表/);
  assert.doesNotMatch(view.container.textContent, /已保存|保存成功|下载完成/); assert.equal(requests, 0);
  assert.equal(downloads.length,1);assert.equal(downloads[0].name,anchor.download);
  anchor.removeEventListener('click',preventNavigation);
  let prevented;
  view.window.document.addEventListener('click',event=>{prevented=event.defaultPrevented;event.preventDefault();},{once:true});
  assert.equal(anchor.textContent,'下载工程包');await view.click(anchor);assert.equal(prevented,false);
  assert.equal(downloads.length,1);assert.equal(anchor.href.includes('project_id='),true);
  await view.render(React.createElement(Dialog, { mode: 'export', project: null, onImported: () => {}, onClose: () => {} }));
  assert.equal(view.container.querySelector('a[download]'), null); assert.match(view.container.textContent, /请先打开一个工程/);
  assert.equal(projectPackageFilename('CON'), '_CON.geospace.zip');
  assert.equal(projectPackageFilename('... '), 'GIS工程.geospace.zip');
});

test('export waits for current edits to be saved, and failed preparation cannot start a download',async t=>{
  const view=await domHarness();t.after(()=>view.cleanup());const pending=deferred(),downloads=[];
  const nativeClick=view.window.HTMLAnchorElement.prototype.click;view.window.HTMLAnchorElement.prototype.click=function(){if(this.isConnected)return nativeClick.call(this);downloads.push(this.download);};
  const props={mode:'export',project:{id:'p',name:'工程'},onImported:()=>{},onClose:()=>{},onBeforeExport:()=>pending.promise};
  await view.render(React.createElement(Dialog,props));
  await view.click(view.container.querySelector('a[download]'));
  assert.deepEqual(downloads,[]);assert.match(view.container.textContent,/正在保存视图/);
  await act(async()=>{pending.resolve();await pending.promise;});assert.equal(downloads.length,1);
  await view.render(null);
  await view.render(React.createElement(Dialog,{...props,onBeforeExport:async()=>{throw new Error('视图保存失败');}}));
  await view.click(view.container.querySelector('a[download]'));
  assert.equal(downloads.length,1);assert.match(view.container.querySelector('[role="alert"]').textContent,/视图保存失败/);
});


test('legacy JSON uses authenticated request proxy and stable import identity', async t => {
  const saved=globalThis.fetch;t.after(()=>{globalThis.fetch=saved;});
  const calls=[],file=new File([JSON.stringify({version:1,layers:[]})],'旧CCB.json');
  globalThis.fetch=async(url,options)=>{calls.push({url,...options});return response({status:201,data:receipt});};
  const upload=createProjectPackageUpload();
  assert.deepEqual(await upload(file),receipt);await upload(file);
  assert.equal(calls[0].url,'/api/geospace/request');
  const first=JSON.parse(calls[0].body),second=JSON.parse(calls[1].body);
  assert.equal(first.path,'/v1/project-packages/legacy');assert.equal(first.body.name,'旧CCB');
  assert.equal(first.body.document.version,1);assert.equal(first.body.request_key,second.body.request_key);
  globalThis.fetch=async()=>response({status:422,data:{detail:'旧格式无效'}});
  await assert.rejects(upload(file),/旧格式无效/);
});

test('QGIS .qgs XML routes through authenticated request proxy with 8 MiB limit and retry identity', async t => {
  const saved = globalThis.fetch; t.after(() => { globalThis.fetch = saved; });
  const calls = [], qgs = new File(['<qgis><title>测试</title></qgis>'], 'study.qgs');
  globalThis.fetch = async (url, options) => { calls.push({ url, ...options }); return response({ status: 201, data: receipt }); };
  const upload = createProjectPackageUpload();
  assert.deepEqual(await upload(qgs, ''), receipt);
  await upload(qgs, '');
  assert.equal(calls[0].url, '/api/geospace/request');
  const first = JSON.parse(calls[0].body), second = JSON.parse(calls[1].body);
  assert.equal(first.path, '/v1/project-packages/qgis');
  assert.equal(first.body.filename, 'study.qgs');
  assert.equal(first.body.xml, '<qgis><title>测试</title></qgis>');
  assert.equal(first.body.name, undefined);
  assert.equal(first.body.request_key, second.body.request_key);

  const oversized = new File(['<qgis/>'], 'huge.qgs');
  Object.defineProperty(oversized, 'size', { value: 8 * 1024 * 1024 + 1 });
  await assert.rejects(upload(oversized), /8 MiB/);
});

test('QGIS .qgz archive streams File directly to project-package endpoint without buffering', async t => {
  const saved = globalThis.fetch; t.after(() => { globalThis.fetch = saved; });
  const file = new File(['zipbytes'], 'study.qgz');
  file.arrayBuffer = () => { throw new Error('must not buffer'); };
  const calls = [];
  globalThis.fetch = async (url, options) => { calls.push({ url, ...options }); return response(); };
  const upload = createProjectPackageUpload();
  assert.deepEqual(await upload(file, '新工程'), receipt);
  assert.equal(calls[0].body, file);
  assert.equal(calls[0].headers['content-type'], 'application/zip');
  assert.equal(calls[0].url, '/api/geospace/project-package?name=' + encodeURIComponent('新工程'));
});

test('ArcGIS .mapx and .aprx upload and export format switcher select .qgis.zip / .arcgis.zip', async t => {
  const saved = globalThis.fetch; t.after(() => { globalThis.fetch = saved; });
  const calls = [], mapx = new File(['{"type":"CIMMapDocument"}'], 'study.mapx');
  globalThis.fetch = async (url, options) => { calls.push({ url, ...options }); return response({ status: 201, data: receipt }); };
  const upload = createProjectPackageUpload();
  assert.deepEqual(await upload(mapx, ''), receipt);
  const reqBody = JSON.parse(calls[0].body);
  assert.equal(reqBody.path, '/v1/project-packages/arcgis');
  assert.equal(reqBody.body.filename, 'study.mapx');

  const aprx = new File(['PK'], 'pro.aprx');
  aprx.arrayBuffer = () => { throw new Error('must not buffer'); };
  await upload(aprx, '');
  assert.equal(calls[1].body, aprx);
  assert.equal(calls[1].url, '/api/geospace/project-package');

  const view = await domHarness(); t.after(() => view.cleanup());
  await view.render(React.createElement(Dialog, { mode: 'export', project: { id: 'p', name: '工程A' }, onImported: () => {}, onClose: () => {} }));
  const select = view.container.querySelector('[aria-label="工程包导出格式"]');
  const anchor = () => view.container.querySelector('a[download]');
  assert.equal(anchor().download, '工程A.geospace.zip');
  select.value = 'qgis';
  await view.event(select, new view.window.Event('change', { bubbles: true }));
  assert.equal(anchor().getAttribute('href'), '/api/geospace/project-package?project_id=p&format=qgis');
  assert.equal(anchor().download, '工程A.qgis.zip');
  select.value = 'arcgis';
  await view.event(select, new view.window.Event('change', { bubbles: true }));
  assert.equal(anchor().getAttribute('href'), '/api/geospace/project-package?project_id=p&format=arcgis');
  assert.equal(anchor().download, '工程A.arcgis.zip');
});

test('local research model export requires selecting a saved model and approving actual input data',async t=>{
  const view=await domHarness();t.after(()=>view.cleanup());
  const savedFetch=globalThis.fetch;t.after(()=>{globalThis.fetch=savedFetch;});
  let requests=[];globalThis.fetch=async(_url,options)=>{
    requests.push(JSON.parse(options.body));
    return response({status:200,data:{models:[{id:'local-model',graph:{name:'Six point workflow',nodes:[{kind:'input',layer_id:'points'}]},revision:3}]}});
  };
  await view.render(React.createElement(Dialog,{mode:'export',project:{id:'proj',name:'Local project',layers:[{id:'points',name:'Six points',resource:{kind:'dataset',id:'dataset1',version:'test'}}]},onImported:()=>{},onClose:()=>{}}));
  const select=async(label,value)=>{const el=view.container.querySelector('[aria-label="'+label+'"]');await act(async()=>{el.value=value;el.dispatchEvent(new view.window.Event('change',{bubbles:true}));});};
  await select('工程包导出格式','research');
  assert.equal(requests[0].path,'/v1/projects/proj/models');
  assert.equal(view.container.querySelector('a[download]'),null);
  await select('研究模型','local-model');
  assert.match(view.container.textContent,/当前模型输入：Six points/);
  assert.equal(view.container.querySelector('a[download]'),null);
  for(let i=0;i<40&&view.container.querySelector('input[type=checkbox]').disabled;i++)await act(async()=>{await new Promise(r=>setTimeout(r,10));});
  await view.click(view.container.querySelector('input[type=checkbox]'));
  const link=view.container.querySelector('a[download]');
  assert.ok(link);
  assert.equal(link.getAttribute('href'),'/api/geospace/project-package?project_id=proj&format=research&model_id=local-model&include_inputs=true&model_revision=3&input_digest='+await researchInputDigest(JSON.stringify([['points','dataset','dataset1','test']])));
  assert.equal(link.download,'Local project.research.geospace.zip');
  await view.click(view.container.querySelector('input[type=checkbox]'));
  assert.equal(view.container.querySelector('a[download]'),null);
});
