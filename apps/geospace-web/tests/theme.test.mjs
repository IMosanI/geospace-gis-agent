import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { browserOptions } from '../scripts/browser-options.mjs';

const appDir = fileURLToPath(new URL('../', import.meta.url)).replace(/\/$/, '');

async function loadThemeModules() {
  const options = browserOptions(appDir);
  delete options.alias;
  const result = await build({
    ...options,
    stdin: {
      contents: `
        export * from "./src/theme";
        export { ThemeToggleButton } from "./src/ThemeToggleButton";
      `,
      resolveDir: appDir,
      loader: 'ts',
    },
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
    jsx: 'automatic',
    external: ['react', 'react/jsx-runtime', 'react-dom', 'react-dom/client'],
  });
  const module = { exports: {} };
  new Function('require', 'module', 'exports', result.outputFiles[0].text)(
    createRequire(import.meta.url),
    module,
    module.exports
  );
  return module.exports;
}

test('theme helpers resolve defaults, persist preference, and sync Android bridge cleanly', async t => {
  const { normalizeTheme, resolveInitialTheme, applyDocumentTheme, THEME_STORAGE_KEY } = await loadThemeModules();
  const prevWindow = globalThis.window;
  const prevDocument = globalThis.document;
  const prevStorage = globalThis.localStorage;
  t.after(() => {
    if (prevWindow === undefined) delete globalThis.window;
    else globalThis.window = prevWindow;
    if (prevDocument === undefined) delete globalThis.document;
    else globalThis.document = prevDocument;
    if (prevStorage === undefined) delete globalThis.localStorage;
    else globalThis.localStorage = prevStorage;
  });

  assert.equal(normalizeTheme('light'), 'light');
  assert.equal(normalizeTheme(' LIGHT '), 'light');
  assert.equal(normalizeTheme('dark'), 'dark');
  assert.equal(normalizeTheme('sepia'), null);
  assert.equal(normalizeTheme(null), null);

  const storageMap = new Map();
  const bridgeCalls = [];
  const desktopCalls = [];
  let bridgeTheme = null;
  let desktopTheme = 'dark';
  const metaAttrs = { content: '#0f131a' };
  const rootEl = { dataset: {}, style: {} };

  globalThis.localStorage = {
    getItem: key => (storageMap.has(key) ? storageMap.get(key) : null),
    setItem: (key, value) => storageMap.set(key, String(value)),
  };
  globalThis.window = {
    GeoSpaceAndroid: {
      getTheme: () => bridgeTheme,
      setTheme: value => bridgeCalls.push(value),
    },
    geospaceDesktop: {
      getTheme: () => desktopTheme,
      setTheme: value => {
        desktopCalls.push(value);
        return Promise.resolve();
      },
    },
  };
  globalThis.document = {
    documentElement: rootEl,
    querySelector: selector =>
      selector === 'meta[name="theme-color"]'
        ? { setAttribute: (name, value) => (metaAttrs[name] = value) }
        : null,
  };

  assert.equal(resolveInitialTheme(), 'dark');
  desktopTheme = 'light';
  assert.equal(resolveInitialTheme(), 'light');

  bridgeTheme = 'dark';
  assert.equal(resolveInitialTheme(), 'dark');
  bridgeTheme = 'light';
  assert.equal(resolveInitialTheme(), 'light');

  storageMap.set(THEME_STORAGE_KEY, 'dark');
  assert.equal(resolveInitialTheme(), 'dark');

  applyDocumentTheme('light');
  assert.equal(rootEl.dataset.theme, 'light');
  assert.equal(rootEl.style.colorScheme, 'light');
  assert.equal(metaAttrs.content, '#ffffff');
  assert.equal(storageMap.get(THEME_STORAGE_KEY), 'light');
  assert.deepEqual(bridgeCalls, ['light']);
  assert.deepEqual(desktopCalls, ['light']);

  applyDocumentTheme('dark', { persist: false, notifyAndroid: false, notifyDesktop: false });
  assert.equal(rootEl.dataset.theme, 'dark');
  assert.equal(rootEl.style.colorScheme, 'dark');
  assert.equal(metaAttrs.content, '#0f131a');
  assert.equal(storageMap.get(THEME_STORAGE_KEY), 'light');
  assert.deepEqual(bridgeCalls, ['light']);
  assert.deepEqual(desktopCalls, ['light']);
});

test('ThemeToggleButton renders desktop and mobile accessible toggles for dark and light themes', async () => {
  const { ThemeToggleButton } = await loadThemeModules();
  const darkDesktop = renderToStaticMarkup(
    React.createElement(ThemeToggleButton, { theme: 'dark', onToggle() {}, variant: 'desktop' })
  );
  assert.match(darkDesktop, /class="gs-theme-toggle"/);
  assert.match(darkDesktop, /aria-label="切换为白色浅色模式"/);
  assert.match(darkDesktop, /aria-pressed="false"/);
  assert.match(darkDesktop, />浅色</);

  const lightDesktop = renderToStaticMarkup(
    React.createElement(ThemeToggleButton, { theme: 'light', onToggle() {}, variant: 'desktop' })
  );
  assert.match(lightDesktop, /aria-label="切换为暗色模式"/);
  assert.match(lightDesktop, /aria-pressed="true"/);
  assert.match(lightDesktop, />暗色</);

  const darkMobile = renderToStaticMarkup(
    React.createElement(ThemeToggleButton, { theme: 'dark', onToggle() {}, variant: 'mobile' })
  );
  assert.match(darkMobile, /class="mobile-theme-btn"/);
  assert.doesNotMatch(darkMobile, />浅色</);
  assert.match(darkMobile, /<svg /);
});

test('standalone.css defines desktop and mobile white light mode surface rules', async () => {
  const css = await readFile(new URL('../src/standalone.css', import.meta.url), 'utf8');
  assert.match(css, /:root\[data-theme="light"\]\s*\{[\s\S]*--dsw-alias-bg-base:\s*#ffffff;/);
  assert.match(css, /:root\[data-theme="light"\]\s+\.mobile-shell\s*\{[\s\S]*--m3-surface:\s*#ffffff;/);
  assert.match(css, /:root\[data-theme="light"\]\s+\.mobile-map-canvas\s+\.maplibregl-ctrl-attrib-button\s*\{\s*filter:\s*none;/);
});
