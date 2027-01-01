import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { transformSync } from 'esbuild';
const code = transformSync(readFileSync(new URL('../src/workbench/file-import.ts', import.meta.url), 'utf8'), { loader: 'ts', format: 'esm' }).code;
const { importEnvelope, uploadTiff } = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));
class Reader {
  readAsDataURL(file) { Promise.resolve(file.content ?? file.arrayBuffer()).then(content => { this.result = 'data:application/octet-stream;base64,' + Buffer.from(content).toString('base64'); this.onload(); }); }
  abort() { this.onabort?.(); }
}
globalThis.FileReader = Reader;
const file = (name, content = 'bytes') => ({ name, size: content.length, content });
const signal = () => new AbortController().signal;
test('direct Shapefile reads each matching component into a restricted bundle', async () => {
  const result = await importEnvelope(['SHP', 'SHX', 'DBF', 'PRJ', 'CPG'].map(ext => file('schools.' + ext)), signal());
  assert.equal(result.filename, 'schools.zip');
  assert.equal(result.components.length, 5);
  assert.equal(result.components[2].filename, 'schools.DBF');
  assert.equal(Buffer.from(result.components[2].content_base64, 'base64').toString(), 'bytes');
  assert.equal(result.content_base64, undefined);
});
test('missing parts, mismatched datasets, duplicates and mixed uploads fail before reading', async () => {
  await assert.rejects(importEnvelope([file('a.shp')], signal()), /shx.*dbf/);
  await assert.rejects(importEnvelope([file('a.shp'), file('b.shx'), file('a.dbf')], signal()), /同名/);
  await assert.rejects(importEnvelope([file('a.shp'), file('a.shx'), file('a.dbf'), file('A.DBF')], signal()), /重复/);
  await assert.rejects(importEnvelope([file('a.shp'), file('b.zip')], signal()), /混合/);
  await assert.rejects(importEnvelope([file('a.json'), file('b.json')], signal()), /一个 GIS/);
});
test('component total size limit and cancellation prevent requests', async () => {
  await assert.rejects(importEnvelope([{ ...file('a.shp'), size: 16 * 1024 * 1024 }, file('a.shx'), file('a.dbf')], signal()), /16 MiB/);
  const controller = new AbortController(); controller.abort();
  await assert.rejects(importEnvelope([file('a.json')], controller.signal), /取消/);
});
test('existing ZIP and GeoJSON remain a single upload envelope', async () => {
  for (const name of ['schools.zip', 'schools.geojson']) {
    const result = await importEnvelope([file(name)], signal());
    assert.equal(result.filename, name);
    assert.equal(result.components, undefined);
    assert.equal(Buffer.from(result.content_base64, 'base64').toString(), 'bytes');
  }
});

test('large TIFF is split into bounded chunks and inspected without one whole-file envelope', async () => {
  const source = new File([new Uint8Array(9 * 1024 * 1024 + 123)], 'large.tif');
  const chunks = [], progress = [];
  const request = async (method, path, body) => {
    if (path === '/v1/files/uploads') return { id: 'session', chunk_size: 4 * 1024 * 1024 };
    if (path.endsWith('/chunks')) {
      const length = Buffer.from(body.content_base64, 'base64').length;
      assert.ok(length <= 4 * 1024 * 1024); chunks.push([body.offset, length]);
      return { offset: body.offset + length };
    }
    if (path.endsWith('/inspect')) return { managed: true, width: 10000 };
    assert.fail('unexpected request ' + method + ' ' + path);
  };
  const prepared = await uploadTiff(source, signal(), request, value => progress.push(value));
  assert.equal(prepared.uploadId, 'session'); assert.equal(prepared.info.managed, true);
  assert.deepEqual(chunks.map(v => v[0]), [0, 4 * 1024 * 1024, 8 * 1024 * 1024]);
  assert.equal(chunks.reduce((sum, v) => sum + v[1], 0), source.size);
  assert.equal(progress.at(-1), 100);
});
test('cancellation while starting receives the upload handle and deletes staging before reading', async () => {
  const controller = new AbortController(), calls = [];
  const request = async (method, path) => {
    calls.push([method, path]);
    if (method === 'POST') { controller.abort(); return { id: 'pending', chunk_size: 1024 }; }
    return { cancelled: true };
  };
  await assert.rejects(uploadTiff(new File(['TIFFbytes'], 'a.tif'), controller.signal, request, () => {}), /取消/);
  assert.deepEqual(calls, [['POST', '/v1/files/uploads'], ['DELETE', '/v1/files/uploads/pending']]);
});
test('failed TIFF chunk cancels staging and files above 1 GiB use the same stream', async () => {
  const calls = [];
  const request = async (method, path) => {
    calls.push([method, path]);
    if (path === '/v1/files/uploads') return { id: 'failed', chunk_size: 1024 };
    if (method === 'DELETE') return {};
    throw new Error('chunk failed');
  };
  await assert.rejects(uploadTiff(new File(['TIFFbytes'], 'a.tif'), signal(), request, () => {}), /chunk failed/);
  assert.equal(calls.at(-1)[0], 'DELETE');
  const before = calls.length;
  const file = {name:'big.tif',size:2**30+1,slice:()=>new Blob(['TIFFbytes'])};
  await assert.rejects(uploadTiff(file,signal(),request,()=>{}), /chunk failed/);
  assert.equal(calls[before][1], '/v1/files/uploads');
  assert.equal(calls.at(-1)[0], 'DELETE');
});

test('GeoJSON replacement re-inspects only the new file, keeps the name and restores keyboard focus', async t => {
  const {compileComponent, domHarness, React} = await import('./helpers/react-dom.mjs');
  const Dialog = await compileComponent(new URL('../src/workbench/FileImportDialog.tsx', import.meta.url), 'FileImportDialog');
  const v = await domHarness();
  t.after(() => v.cleanup());
  const trigger = document.body.appendChild(document.createElement('button'));
  trigger.focus();
  const requests = [];
  globalThis.fetch = async (_, options) => {
    const {body} = JSON.parse(options.body);
    requests.push(body.filename);
    return body.filename === 'bad.geojson'
      ? {ok:false, json:async()=>({status:422,data:{detail:'第 2 行第 8 列'}})}
      : {ok:true, json:async()=>({status:200,data:{kind:'vector',layers:[{name:'fixed',crs:'EPSG:4326'}]}})};
  };
  let closed = false;
  await v.render(React.createElement(Dialog, {file:file('bad.geojson'),onClose(){closed=true;}}));
  const name = v.container.querySelector('.gs-tool-fields input');
  assert.equal(document.activeElement,name);
  await v.setInput(name,'我的采样点');
  assert.match(v.container.textContent,/第 2 行第 8 列/);
  const chooser = v.container.querySelector('input[type=file]');
  Object.defineProperty(chooser,'files',{value:[file('fixed.geojson')]});
  await v.event(chooser,new Event('change',{bubbles:true}));
  assert.deepEqual(requests,['bad.geojson','fixed.geojson']);
  assert.equal(name.value,'我的采样点');
  assert.equal(v.container.querySelector('[role=alert]'),null);
  assert.equal(v.container.querySelector('footer button').disabled,false);
  await v.event(name,new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  assert.ok(closed);
  await v.render(null);
  assert.equal(document.activeElement,trigger);
});

test('incomplete Shapefile and truncated TIFF allow a new selection without losing the user label', async t => {
  const {compileComponent, domHarness, React} = await import('./helpers/react-dom.mjs');
  const Dialog = await compileComponent(new URL('../src/workbench/FileImportDialog.tsx', import.meta.url), 'FileImportDialog');
  const v = await domHarness(); t.after(() => v.cleanup());
  const inspections=[];
  globalThis.fetch=async (_,options)=>{
    const {path,body}=JSON.parse(options.body);inspections.push({path,body});
    return {ok:true,json:async()=>({status:200,data:{kind:'vector',layers:[{name:'new',crs:'EPSG:4326'}]}})};
  };
  for(const [broken,message,replacement] of [
    [file('sites.shp'),/缺少同名配套文件：shx、dbf/,[file('sites.shp'),file('sites.shx'),file('sites.dbf')]],
    [file('broken.tif','II*'),/TIFF 文件为空或不完整/,[file('replacement.geojson')]],
  ]){
    await v.render(React.createElement(Dialog,{file:broken,onClose(){}}));
    const label=v.container.querySelector('.gs-tool-fields input');
    await v.setInput(label,'保留名称');
    assert.match(v.container.querySelector('[role=alert]').textContent,message);
    assert.equal(v.container.querySelector('footer button').disabled,true);
    const chooser=v.container.querySelector('input[type=file]');
    assert.ok(chooser.multiple);
    Object.defineProperty(chooser,'files',{value:replacement});
    await v.event(chooser,new Event('change',{bubbles:true}));
    assert.equal(v.container.querySelector('[role=alert]'),null);
    assert.equal(label.value,'保留名称');
    assert.equal(v.container.querySelector('footer button').disabled,false);
    assert.equal(inspections.at(-1).path,'/v1/files/inspect');
    if(broken.name.endsWith('.shp'))assert.equal(inspections.at(-1).body.components.length,3);
    await v.render(null);
  }
});

const shapeCode=transformSync(readFileSync(new URL('../src/workbench/shapefile.ts',import.meta.url),'utf8'),{loader:'ts',format:'esm'}).code;
const {groupImports,folderGroups,matchFolder}=await import('data:text/javascript;base64,'+Buffer.from(shapeCode).toString('base64'));
test('SHP folder imports separate sibling directories, mixed formats and casing',()=>{
  const names=['a/360000.dbf','a/360000.SHP','a/360000.shx','a/map.tif','b/360000.shp','b/360000.DBF','b/360000.SHX','b/notes.txt','b/orphan.prj'];
  const entries=names.map(path=>({name:path.split('/')[1],webkitRelativePath:path}));
  const groups=folderGroups(entries);
  assert.deepEqual(groups.map(g=>g.length),[3,3]);
  assert.ok(groups[1].every(f=>f.webkitRelativePath.startsWith('b/')));
  assert.equal(groupImports(entries.slice(0,7)).length,3);
});
test('browser matches selected SHP contents before adopting files from a folder',async()=>{
  const picked=new File(['123'],'roads.shp',{lastModified:10});
  const files=[picked,new File(['x'],'ROADS.shx'),new File(['d'],'roads.DBF'),new File(['a'],'roads.CPG'),new File(['o'],'other.dbf')];
  assert.deepEqual((await matchFolder(picked,files)).map(x=>x.name),['roads.shp','ROADS.shx','roads.DBF','roads.CPG']);
  await assert.rejects(matchFolder(new File(['456'],'roads.shp'),files),/内容不同/);
  await assert.rejects(matchFolder(new File(['123'],'roads.shp',{lastModified:99}),files,true),/不一致/);
  await assert.rejects(matchFolder(picked,[...files,picked]),/只有一份/);
});
