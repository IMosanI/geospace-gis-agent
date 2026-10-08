import test from 'node:test';
import assert from 'node:assert/strict';
import { mapPreviewBytes, mapPreviewInfo, mapPreviewPath, readMapPreview } from '../src/workbench/mapPreview.mjs';

const artifact = { type: 'MapLayout', title: '香港专题地图', format: 'pdf', projection: 'EPSG:32650', metadata: { project_id: 'project-a' }, preview_url: '/v1/artifacts/map-a/assets/map.png' };
const png = { encoding: 'base64', media_type: 'image/png', data: btoa(String.fromCharCode(137, 80, 78, 71, 13, 10, 26, 10)) };

test('map preview accepts only the current map PNG asset and reports real metadata without assuming an active project', () => {
  assert.equal(mapPreviewPath('map-a', artifact), artifact.preview_url);
  assert.deepEqual(mapPreviewInfo(artifact), { title: '香港专题地图', format: 'pdf', project: 'project-a', projection: 'EPSG:32650' });
  assert.equal(mapPreviewInfo({ ...artifact, metadata: {} }).project, '未记录');
  assert.throws(() => mapPreviewPath('map-a', { ...artifact, type: 'RasterResult' }), /不是地图/);
  assert.throws(() => mapPreviewPath('map-a', { ...artifact, preview_url: null }), /未生成 PNG/);
  assert.throws(() => mapPreviewPath('map-a', { ...artifact, preview_url: '/v1/artifacts/other/assets/map.png' }), /不属于当前/);
  assert.throws(() => mapPreviewPath('map-a', { ...artifact, preview_url: 'https://example.com/map.png' }), /不属于当前/);
});

test('authenticated preview responses must contain decodable PNG bytes', () => {
  assert.deepEqual([...mapPreviewBytes(png)], [137, 80, 78, 71, 13, 10, 26, 10]);
  assert.throws(() => mapPreviewBytes({ ...png, media_type: 'image/svg+xml' }), /不是 PNG/);
  assert.throws(() => mapPreviewBytes({ ...png, data: 'bad!base64' }), /无法解码/);
  assert.throws(() => mapPreviewBytes({ ...png, data: btoa('not a PNG') }), /不是有效 PNG/);
});

test('metadata then preview use only the authenticated request function and share its cancellation signal', async () => {
  const controller = new AbortController(), calls = [], accepted = [];
  const result = await readMapPreview('map-a', async (...args) => { calls.push(args); return calls.length === 1 ? artifact : png; }, controller.signal, value => accepted.push(value));
  assert.equal(result.artifact, artifact);
  assert.equal(accepted[0], artifact);
  assert.deepEqual(calls.map(call => call.slice(0, 2)), [['GET', '/v1/artifacts/map-a'], ['GET', artifact.preview_url]]);
  assert.ok(calls.every(call => call[3] === controller.signal));
});

test('late metadata and image responses after cancellation cannot become the next artifact preview', async () => {
  const metadataAbort = new AbortController(); let finishMetadata, requestedImage = false;
  const lateMetadata = readMapPreview('map-a', async () => { if (finishMetadata) requestedImage = true; return new Promise(resolve => { finishMetadata = resolve; }); }, metadataAbort.signal);
  metadataAbort.abort(); finishMetadata(artifact);
  assert.equal(await lateMetadata, null);
  assert.equal(requestedImage, false);
  const imageAbort = new AbortController(); let finishImage;
  const lateImage = readMapPreview('map-a', async (_method, path) => path.endsWith('/map-a') ? artifact : new Promise(resolve => { finishImage = resolve; }), imageAbort.signal);
  await Promise.resolve(); imageAbort.abort(); finishImage(png);
  assert.equal(await lateImage, null);
});
