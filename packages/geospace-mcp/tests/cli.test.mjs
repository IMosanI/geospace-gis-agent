import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { PassThrough } from 'node:stream';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { runCli } from '../src/cli.mjs';

const execFileAsync = promisify(execFile);
const TINY_PNG_BASE64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';

function startCliMock() {
  const server = http.createServer(async (req, res) => {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    const body = chunks.length && req.headers['content-type']?.includes('json') ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : null;
    const url = new URL(req.url, 'http://127.0.0.1');
    const json = (status, data) => {
      res.writeHead(status, { 'content-type': 'application/json' });
      res.end(JSON.stringify(data));
    };

    if (url.pathname === '/v1/system/status') {
      return json(200, {
        service: 'geospace-gis',
        service_version: '0.1.0',
        protocol_version: 1,
        ready: true,
        features: ['projects', 'persistent_tasks', 'model_builder', 'tool_search', 'system_status', 'project_sources', 'project_references'],
      });
    }
    if (url.pathname === '/v1/projects' && req.method === 'POST') return json(201, { id: 'p-cli', name: body.name, revision: 1, layers: [] });
    if (url.pathname === '/v1/projects' && req.method === 'GET') return json(200, { projects: [{ id: 'p-cli', name: 'CLI Proj' }] });
    if (url.pathname === '/v1/projects/p-cli') {
      return json(200, {
        id: 'p-cli',
        name: 'CLI Proj',
        revision: 1,
        layers: [{ id: 'l-1', name: 'Dem', visible: true, resource: { kind: 'raster', id: 'r-1', version: 'v1' } }],
      });
    }
    if (url.pathname === '/v1/projects/p-cli/tasks') return json(202, { id: 't1', status: 'queued' });
    if (url.pathname === '/v1/projects/p-cli/tasks/t1/wait') return json(200, { id: 't1', status: 'failed', error: 'tool execution failed' });
    if (url.pathname === '/v1/projects/p-cli/layers/l-1/content') {
      return json(200, {
        kind: 'raster',
        descriptor: { id: 'r-1', name: 'Dem', crs: 'EPSG:4326', width: 10, height: 10, count: 1 },
        preview_url: '/v1/rasters/r-1/preview.png',
        bounds: [100, 30, 101, 31],
        download_url: '/v1/rasters/r-1/download.tif',
      });
    }
    if (url.pathname === '/v1/rasters/r-1/preview.png') {
      res.writeHead(200, { 'content-type': 'image/png' });
      return res.end(Buffer.from(TINY_PNG_BASE64, 'base64'));
    }
    if (url.pathname === '/v1/tools/search') return json(200, { tools: [{ id: 'raster.otsu', name: 'Otsu Threshold' }] });
    if (url.pathname === '/v1/formats') return json(200, { export: { vector: { gpkg: {} }, raster: { cog: {} } } });
    if (url.pathname === '/v1/files/convert' && req.method === 'POST') {
      res.writeHead(200, { 'content-type': 'application/geopackage+sqlite3' });
      return res.end(Buffer.from('cli-gpkg-' + body.target_crs));
    }
    if (url.pathname === '/v1/projects/p-cli/layers/l-1/export' && req.method === 'POST') {
      res.writeHead(200, { 'content-type': 'image/tiff' });
      return res.end(Buffer.from('cli-cog-' + body.format));
    }
    return json(404, { detail: `Not found: ${url.pathname}` });
  });

  return new Promise(resolve => {
    server.listen(0, '127.0.0.1', () => {
      resolve({ server, origin: `http://127.0.0.1:${server.address().port}` });
    });
  });
}

test('CLI executes status, projects create, tools search, preview --out, and errors cleanly', async () => {
  const mock = await startCliMock();
  const outDir = await mkdtemp(join(tmpdir(), 'geospace-cli-test-'));
  const binPath = new URL('../bin/geospace.mjs', import.meta.url).pathname;

  try {
    const { stdout: statusOut } = await execFileAsync(process.execPath, [binPath, '--backend-url', mock.origin, 'status']);
    assert.equal(JSON.parse(statusOut).state, 'ready');

    const { stdout: createOut } = await execFileAsync(process.execPath, [binPath, '--backend-url', mock.origin, 'projects', 'create', 'Demo']);
    assert.equal(JSON.parse(createOut).id, 'p-cli');

    await assert.rejects(
      execFileAsync(process.execPath, [binPath, '--backend-url', mock.origin, 'run', 'p-cli', 'vector.buffer', '--input', '{}']),
      error => error.code === 1 && JSON.parse(error.stdout).status === 'failed'
    );

    const { stdout: toolOut } = await execFileAsync(process.execPath, [binPath, '--backend-url', mock.origin, 'tools', 'search', 'otsu']);
    assert.equal(JSON.parse(toolOut).tools[0].id, 'raster.otsu');

    const previewFile = join(outDir, 'dem.png');
    const { stdout: prevOut } = await execFileAsync(process.execPath, [
      binPath, '--backend-url', mock.origin, 'preview', 'p-cli', 'Dem', '--out', previewFile,
    ]);
    assert.equal(JSON.parse(prevOut).saved_path, previewFile);
    assert.equal((await readFile(previewFile)).length, Buffer.from(TINY_PNG_BASE64, 'base64').length);

    const { stdout: fmtOut } = await execFileAsync(process.execPath, [binPath, '--backend-url', mock.origin, 'convert', 'formats']);
    assert.ok(JSON.parse(fmtOut).export.vector.gpkg);

    const inGj = join(outDir, 'in.geojson');
    const outGpkg = join(outDir, 'out.gpkg');
    await writeFile(inGj, JSON.stringify({ type: 'FeatureCollection', features: [] }));
    const { stdout: convOut } = await execFileAsync(process.execPath, [
      binPath, '--backend-url', mock.origin, 'convert', inGj, outGpkg, '--target-crs', 'EPSG:4547',
    ]);
    assert.equal(JSON.parse(convOut).converted, true);
    assert.equal(await readFile(outGpkg, 'utf8'), 'cli-gpkg-EPSG:4547');

    const outCog = join(outDir, 'dem-cog.tif');
    const { stdout: expOut } = await execFileAsync(process.execPath, [
      binPath, '--backend-url', mock.origin, 'export', 'p-cli', 'raster', 'Dem', '--out', outCog, '--format', 'cog',
    ]);
    assert.equal(JSON.parse(expOut).format, 'cog');
    assert.equal(await readFile(outCog, 'utf8'), 'cli-cog-cog');

    // runCli in-process compact + unknown command returns exit code 1
    const stdout = new PassThrough();
    const stderr = new PassThrough();
    let errText = '';
    stderr.on('data', d => { errText += d.toString('utf8'); });
    const code = await runCli(['--backend-url', mock.origin, 'nonexistent-cmd'], { stdout, stderr });
    assert.equal(code, 1);
    assert.match(errText, /Unknown command/);
  } finally {
    await rm(outDir, { recursive: true, force: true });
    await new Promise(r => mock.server.close(r));
  }
});
