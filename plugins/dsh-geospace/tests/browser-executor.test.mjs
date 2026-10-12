import test from 'node:test';
import assert from 'node:assert/strict';
import { executeInWorker } from '../src/processing/executor.mjs';
import { prepareBrowserJob, draftIdentity } from '../src/processing/job.mjs';
function fake() {
  let created = 0, revoked = 0, instance;
  class Worker { constructor() { created++; instance = this; } terminate() { this.terminated = true; } postMessage(value) { this.payload = value; } }
  return { options: { WorkerCtor: Worker, urlApi: { createObjectURL: () => 'blob:test', revokeObjectURL: () => revoked++ } }, get instance() { return instance; }, counts: () => [created, revoked] };
}
test('worker success, error, cancellation and timeout each destroy their worker and URL', async () => {
  for (const mode of ['success', 'error', 'abort', 'timeout']) {
    const f = fake(), abort = new AbortController();
    const promise = executeInWorker('source', { tool_id: 't' }, { ...f.options, signal: abort.signal, timeoutMs: 10 });
    if (mode === 'success') { f.instance.onmessage({ data: { result: { type: 'FeatureCollection' } } }); assert.equal((await promise).type, 'FeatureCollection'); }
    else { if (mode === 'error') f.instance.onmessage({ data: { error: 'invalid topology' } }); else if (mode === 'abort') abort.abort(); await assert.rejects(promise); }
    assert.equal(f.instance.terminated, true); assert.deepEqual(f.counts(), [1, 1]);
  }
  const f = fake(), abort = new AbortController(); abort.abort(); await assert.rejects(executeInWorker('', {}, { ...f.options, signal: abort.signal }), { name: 'AbortError' }); assert.deepEqual(f.counts(), [0, 0]);
});
test('worker initialization and message decoding failures also release resources', async () => {
  const f = fake(); const promise = executeInWorker('', {}, f.options); f.instance.onmessageerror(); await assert.rejects(promise, /解码/); assert.deepEqual(f.counts(), [1, 1]);
  let revoked = false;
  await assert.rejects(executeInWorker('', {}, { WorkerCtor: class { constructor() { throw new Error('CSP'); } }, urlApi: { createObjectURL: () => 'blob:1', revokeObjectURL: () => { revoked = true; } } }), /CSP/);
  assert.equal(revoked, true);
});
const tool = { id: 'vector.query', version: '2.0.0' }, input = { source: { kind: 'dataset', id: 'd' } };
const layer = { id: 'l', resource: { kind: 'dataset', id: 'd', version: 'v' } }, project = { id: 'p', layers: [layer] };
const contents = { l: { kind: 'vector', descriptor: { feature_count: 0 }, geojson: { type: 'FeatureCollection', features: [] } } };
test('job snapshot binds full data and exact project resource versions, refusing partial data', () => {
  const job = prepareBrowserJob(tool, input, project, contents, '结果', 'key');
  assert.equal(job.publication.sources.source.resource.version, 'v'); assert.equal(job.project_id, 'p'); assert.equal(job.publication.request.implementation_id, 'browser-jsts');
  input.source.id = 'changed'; assert.equal(job.computation.input.source.id, 'd'); input.source.id = 'd';
  assert.throws(() => prepareBrowserJob(tool, input, project, { l: { ...contents.l, descriptor: { feature_count: 1 } } }, '', 'key'), /完整/);
  assert.throws(() => prepareBrowserJob(tool, input, { id: 'other', layers: [] }, contents, '', 'key'), /完整/);
});
test('draft result survives view changes and new unrelated layers, but not changed inputs or source versions', () => {
  const id = draftIdentity(tool, input, project, 'name');
  assert.equal(draftIdentity(tool, input, { ...project, revision: 99, layers: [...project.layers, { id: 'other', resource: { kind: 'dataset', id: 'new', version: 'v' } }] }, 'name'), id);
  assert.notEqual(draftIdentity(tool, input, { ...project, layers: [{ ...layer, resource: { ...layer.resource, version: 'changed' } }] }, 'name'), id);
  assert.notEqual(draftIdentity(tool, { ...input, bbox: [1, 2, 3, 4] }, project, 'name'), id);
});
