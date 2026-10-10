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
test('failed TIFF chunk cancels staging and files above 1 GiB never start', async () => {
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
  await assert.rejects(uploadTiff({ size: 1024 * 1024 * 1024 + 1 }, signal(), request, () => {}), /1 GiB/);
  assert.equal(calls.length, before);
});
