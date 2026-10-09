import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { transformSync } from 'esbuild';
const code = transformSync(readFileSync(new URL('../src/workbench/file-import.ts', import.meta.url), 'utf8'), { loader: 'ts', format: 'esm' }).code;
const { importEnvelope } = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));
class Reader {
  readAsDataURL(file) { this.result = 'data:application/octet-stream;base64,' + Buffer.from(file.content).toString('base64'); queueMicrotask(() => this.onload()); }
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
