import assert from 'node:assert/strict';
import { mkdtemp, mkdir, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';
import {
  detectDevBackend,
  isAllowedExternalUrl,
  isAllowedWindowUrl,
  normalizeTheme,
  normalizeThemeSource,
  pickExistingRuntime,
  readDesktopThemeSource,
  resolveDesktopConfig,
  themeBackgroundColor,
  themePrefsPath,
  writeDesktopThemeSource,
} from '../src/config.mjs';
import { startDevPythonBackend } from '../src/dev-backend.mjs';

const desktopRoot = resolve(import.meta.dirname, '..');
const repoRoot = resolve(desktopRoot, '../..');

test('resolveDesktopConfig resolves dev vs packaged paths and enforces safe bounds', () => {
  const devCfg = resolveDesktopConfig({
    isPackaged: false,
    appRoot: desktopRoot,
    env: {},
    home: '/home/tester',
    platform: 'linux',
    arch: 'x64',
  });
  assert.equal(devCfg.port, 0);
  assert.equal(devCfg.host, '127.0.0.1');
  assert.equal(devCfg.webAppRoot, resolve(desktopRoot, '../geospace-web'));
  assert.equal(devCfg.homeDir, resolve('/home/tester', '.geospace', 'standalone'));
  assert.equal(devCfg.runtimeCandidates.length, 2);

  const pkgCfg = resolveDesktopConfig({
    isPackaged: true,
    appRoot: '/opt/GeoSpace/resources/app.asar',
    resourcesPath: '/opt/GeoSpace/resources',
    env: { GEOSPACE_PORT: '18780', GEOSPACE_DEV_URL: 'http://127.0.0.1:5173/' },
    home: '/home/tester',
    platform: 'win32',
    arch: 'x64',
  });
  assert.equal(pkgCfg.port, 18780);
  assert.equal(pkgCfg.devUrl, 'http://127.0.0.1:5173/');
  assert.equal(pkgCfg.webAppRoot, resolve('/opt/GeoSpace/resources', 'web-app'));
  assert.equal(pkgCfg.runtimeCandidates[0], resolve('/opt/GeoSpace/resources', 'runtimes', 'win32-x64'));

  assert.throws(
    () => resolveDesktopConfig({ env: { GEOSPACE_DEV_URL: 'file:///etc/passwd' } }),
    /http\/https/,
  );
  assert.throws(
    () => resolveDesktopConfig({ env: { GEOSPACE_PORT: '99999' } }),
    /0-65535/,
  );
});

test('pickExistingRuntime honors priority order and detects repo dev backend', async (t) => {
  const tmp = await mkdtemp(join(tmpdir(), 'gs-desktop-rt-'));
  t.after(() => rm(tmp, { recursive: true, force: true }));

  const first = join(tmp, 'explicit');
  const second = join(tmp, 'shared');
  await mkdir(second, { recursive: true });
  await writeFile(join(second, 'manifest.json'), '{}');

  assert.equal(await pickExistingRuntime([first, second]), second);
  await mkdir(first, { recursive: true });
  await writeFile(join(first, 'manifest.json'), '{}');
  assert.equal(await pickExistingRuntime([first, second]), first);
  assert.equal(await pickExistingRuntime([join(tmp, 'missing')]), null);

  const devPy = detectDevBackend(repoRoot);
  assert.ok(devPy, 'Expected repo .venv and backend/app/main.py for desktop dev mode');
  assert.ok(devPy.backendDir.endsWith('backend'));
});

test('navigation and external link guards block non-HTTP schemes and cross-origin hijacks', () => {
  assert.equal(isAllowedExternalUrl('https://example.org/docs'), true);
  assert.equal(isAllowedExternalUrl('http://127.0.0.1:18780/'), true);
  for (const bad of ['file:///etc/passwd', 'javascript:alert(1)', 'data:text/html,<script>', 'not a url']) {
    assert.equal(isAllowedExternalUrl(bad), false);
  }

  const origin = 'http://127.0.0.1:18780';
  assert.equal(isAllowedWindowUrl('http://127.0.0.1:18780/?view=assistant&project_id=p1', origin), true);
  assert.equal(isAllowedWindowUrl('data:text/html;charset=utf-8,<h1>Loading</h1>', origin), true);
  assert.equal(isAllowedWindowUrl('https://evil.invalid/', origin), false);
  assert.equal(isAllowedWindowUrl('http://127.0.0.1:9999/', origin), false);
});

test('desktop dev stack boots real Python GIS service + geospace-web host and tears down cleanly', async (t) => {
  const cfg = resolveDesktopConfig({ isPackaged: false, appRoot: desktopRoot, env: {} });
  const devPy = detectDevBackend(cfg.repoRoot);
  assert.ok(devPy);

  const tmpHome = await mkdtemp(join(tmpdir(), 'gs-desktop-e2e-'));
  let webApp = null;
  let devBackend = null;
  t.after(async () => {
    await Promise.allSettled([
      webApp ? webApp.close() : Promise.resolve(),
      devBackend ? devBackend.stop() : Promise.resolve(),
    ]);
    await rm(tmpHome, { recursive: true, force: true });
  });

  devBackend = await startDevPythonBackend({
    ...devPy,
    dataDir: join(tmpHome, 'gis-data'),
    startupTimeout: 30000,
  });

  const { startApp } = await import(pathToFileURL(cfg.webServerEntry).href);
  webApp = await startApp({
    port: cfg.port,
    host: cfg.host,
    home: tmpHome,
    backendUrl: devBackend.origin,
    publicRoot: cfg.publicRoot,
  });

  const htmlRes = await fetch(webApp.origin + '/');
  assert.equal(htmlRes.status, 200);
  const html = await htmlRes.text();
  assert.match(html, /GeoSpace/);

  const statusRes = await fetch(webApp.origin + '/api/geospace/status');
  assert.equal(statusRes.status, 200);
  const statusJson = await statusRes.json();
  assert.equal(statusJson.state, 'ready');

  const sysRes = await fetch(webApp.origin + '/api/geospace/request', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ method: 'GET', path: '/v1/system/status' }),
  });
  assert.equal(sysRes.status, 200);
  const sysJson = await sysRes.json();
  assert.equal(sysJson.status, 200);
  assert.equal(sysJson.data.ready, true);
  assert.ok(sysJson.data.features.includes('desktop_model_interop'));
});

test('Electron ESM main entry avoids top-level await deadlock', async () => {
  const mainSource = await readFile(join(desktopRoot, 'src', 'main.mjs'), 'utf8');
  assert.doesNotMatch(mainSource, /\bawait\s+app\.whenReady\b/);
  // Strip block comments, line comments, and string literals then check brace depth 0 for await
  const stripped = mainSource
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/\/\/[^\n]*/g, '')
    .replace(/(['"`])(?:\\.|(?!\1).)*\1/gs, '""');
  let depth = 0;
  for (let i = 0; i < stripped.length; i += 1) {
    const ch = stripped[i];
    if (ch === '{') depth += 1;
    else if (ch === '}') depth = Math.max(0, depth - 1);
    else if (depth === 0 && stripped.slice(i, i + 6).match(/^await\s/) && (i === 0 || !/[A-Za-z0-9_$]/.test(stripped[i - 1]))) {
      assert.fail(`Unexpected top-level await in src/main.mjs near offset ${i}`);
    }
  }
});

test('desktop theme helpers normalize, default safely on corrupt JSON, and round-trip prefs', async (t) => {
  assert.equal(normalizeTheme('light'), 'light');
  assert.equal(normalizeTheme(' DARK '), 'dark');
  assert.equal(normalizeTheme('system'), null);
  assert.equal(normalizeThemeSource('system'), 'system');
  assert.equal(normalizeThemeSource(' Light '), 'light');
  assert.equal(normalizeThemeSource('auto'), null);
  assert.equal(themeBackgroundColor('light'), '#ffffff');
  assert.equal(themeBackgroundColor('dark'), '#0f131a');

  const tmpHome = await mkdtemp(join(tmpdir(), 'gs-desktop-theme-'));
  t.after(() => rm(tmpHome, { recursive: true, force: true }));

  assert.equal(readDesktopThemeSource(tmpHome), 'system');

  await writeFile(themePrefsPath(tmpHome), '{invalid json', 'utf8');
  assert.equal(readDesktopThemeSource(tmpHome), 'system');

  assert.throws(() => writeDesktopThemeSource(tmpHome, 'sepia'), /light、dark 或 system/);

  assert.equal(writeDesktopThemeSource(tmpHome, 'LIGHT'), 'light');
  assert.equal(readDesktopThemeSource(tmpHome), 'light');

  assert.equal(writeDesktopThemeSource(tmpHome, 'system'), 'system');
  assert.equal(readDesktopThemeSource(tmpHome), 'system');
});

test('desktop main and preload expose nativeTheme and IPC theme synchronization contracts', async () => {
  const mainSource = await readFile(join(desktopRoot, 'src', 'main.mjs'), 'utf8');
  const preloadSource = await readFile(join(desktopRoot, 'src', 'preload.cjs'), 'utf8');

  assert.match(mainSource, /\bnativeTheme\b/);
  assert.match(mainSource, /nativeTheme\.themeSource\s*=/);
  assert.match(mainSource, /ipcMain\.handle\(['"]geospace:set-theme['"]/);
  assert.match(mainSource, /ipcMain\.on\(['"]geospace:get-theme-sync['"]/);

  assert.match(preloadSource, /\bgetTheme\s*:/);
  assert.match(preloadSource, /\bsetTheme\s*:/);
  assert.match(preloadSource, /\bonThemeChanged\s*:/);
});
