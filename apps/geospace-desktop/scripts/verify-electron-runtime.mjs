import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { mkdtemp, mkdir, rm, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';

const require = createRequire(import.meta.url);
const desktopRoot = resolve(import.meta.dirname, '..');
const repoRoot = resolve(desktopRoot, '../..');
const electronBinary = require('electron');

const tmpHome = await mkdtemp(join(tmpdir(), 'gs-electron-runtime-'));
const mockBackend = createServer((req, res) => {
  res.writeHead(200, { 'content-type': 'application/json' });
  res.end(
    JSON.stringify(
      req.url === '/v1/system/status'
        ? {
            service: 'geospace-gis',
            service_version: 'test',
            protocol_version: 1,
            ready: true,
            features: ['projects', 'model_builder'],
          }
        : { revision: 1 },
    ),
  );
});

try {
  await new Promise((resolveDone) => mockBackend.listen(0, '127.0.0.1', resolveDone));
  const serverEntryUrl = pathToFileURL(resolve(repoRoot, 'apps/geospace-web/dist/server.mjs')).href;
  const backendOrigin = `http://127.0.0.1:${mockBackend.address().port}`;
  const smokeScript = `
    import { startApp } from ${JSON.stringify(serverEntryUrl)};
    const app = await startApp({
      port: 0,
      home: ${JSON.stringify(tmpHome)},
      backendUrl: ${JSON.stringify(backendOrigin)},
    });
    const htmlRes = await fetch(app.origin + '/');
    const html = await htmlRes.text();
    const statusRes = await fetch(app.origin + '/api/geospace/status');
    const statusJson = await statusRes.json();
    await app.close();
    console.log(JSON.stringify({
      electronVersion: process.versions.electron,
      nodeVersion: process.versions.node,
      htmlStatus: htmlRes.status,
      hasGeoSpaceTitle: html.includes('GeoSpace'),
      gisState: statusJson.state,
    }));
  `;

  const result = spawnSync(
    electronBinary,
    ['--input-type=module', '-e', smokeScript],
    {
      cwd: resolve(repoRoot, 'apps/geospace-web'),
      env: { ...process.env, ELECTRON_RUN_AS_NODE: '1' },
      encoding: 'utf8',
      timeout: 30000,
    },
  );
  assert.equal(result.status, 0, `Electron runtime failed:\nstdout=${result.stdout}\nstderr=${result.stderr}`);
  const parsed = JSON.parse(result.stdout.trim().split('\n').pop());
  assert.ok(parsed.electronVersion);
  assert.equal(parsed.htmlStatus, 200);
  assert.equal(parsed.hasGeoSpaceTitle, true);
  assert.equal(parsed.gisState, 'ready');
  console.log('Verified GeoSpace server bundle inside Electron Node runtime:', parsed.electronVersion);
} finally {
  mockBackend.closeAllConnections();
  mockBackend.close();
  await rm(tmpHome, { recursive: true, force: true });
}
