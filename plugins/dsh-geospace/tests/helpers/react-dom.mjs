import { build } from 'esbuild';
import { JSDOM } from 'jsdom';
import React, { act } from 'react';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

export { React, act };

export async function compileComponent(entry, name, plugins = []) {
  const browserWorker = { name: 'browser-worker-bundle', setup(b) {
    b.onResolve({ filter: /^geospace-(browser|wasm|raster)-worker$/ }, args => ({ path: args.path, namespace: 'browser-worker' }));
    b.onLoad({ filter: /.*/, namespace: 'browser-worker' }, async args => {
      const worker = await build({ entryPoints: [fileURLToPath(new URL(args.path === 'geospace-wasm-worker' ? '../../src/processing/wasm-worker.mjs' : args.path === 'geospace-raster-worker' ? '../../src/processing/raster-worker.mjs' : '../../src/processing/worker.mjs', import.meta.url))], bundle: true, write: false, minify: true, format: 'iife', platform: 'browser', target: 'es2022', define: {'import.meta.url':'"about:blank"'} });
      return { contents: 'export default ' + JSON.stringify(worker.outputFiles[0].text), loader: 'js' };
    });
  } };
  const result = await build({ entryPoints: [fileURLToPath(entry)], bundle: true, write: false, format: 'cjs', platform: 'node', target: 'node22', jsx: 'automatic', external: ['react', 'react/jsx-runtime', 'react-dom', 'react-dom/client'], loader: { '.css': 'text' }, plugins: [...plugins, browserWorker] });
  const module = { exports: {} };
  new Function('require', 'module', 'exports', result.outputFiles[0].text)(createRequire(import.meta.url), module, module.exports);
  return module.exports[name];
}

export function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

export async function domHarness() {
  const dom = new JSDOM('<!doctype html><html><body><div id="test-root"></div></body></html>', { url: 'http://test.invalid/', pretendToBeVisual: true });
  const window = dom.window, saved = new Map(), modalCalls = [], promptCalls = [];
  function expose(key, value) {
    saved.set(key, Object.getOwnPropertyDescriptor(globalThis, key));
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
  }
  for (const key of ['window', 'document', 'navigator', 'HTMLElement', 'HTMLInputElement', 'HTMLDialogElement', 'Event', 'MouseEvent', 'KeyboardEvent', 'CustomEvent', 'localStorage']) expose(key, key === 'window' ? window : window[key]);
  expose('IS_REACT_ACT_ENVIRONMENT', true);
  expose('fetch', async () => { throw new Error('Unexpected network request in DOM test'); });
  window.prompt = (...args) => { promptCalls.push(args); throw new Error('window.prompt must not be used'); };
  expose('prompt', window.prompt);
  // JSDOM lacks the native modal top layer; retain its open/close semantics.
  window.HTMLDialogElement.prototype.showModal = function () { this.open = true; modalCalls.push(this); };
  window.HTMLDialogElement.prototype.close = function () { this.open = false; };
  const captures = new WeakMap();
  window.HTMLElement.prototype.setPointerCapture = function (id) { captures.set(this, id); };
  window.HTMLElement.prototype.hasPointerCapture = function (id) { return captures.get(this) === id; };
  window.HTMLElement.prototype.releasePointerCapture = function (id) { if (captures.get(this) === id) captures.delete(this); };
  const { createRoot } = await import('react-dom/client');
  const container = window.document.getElementById('test-root'), root = createRoot(container);
  return {
    window, container, modalCalls, promptCalls,
    async render(element) { await act(async () => { root.render(element); }); },
    async setInput(input, value) {
      await act(async () => {
        Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set.call(input, value);
        input.dispatchEvent(new window.Event('input', { bubbles: true }));
      });
    },
    async submit(form) {
      const event = new window.Event('submit', { bubbles: true, cancelable: true });
      await act(async () => { form.dispatchEvent(event); });
      return event;
    },
    async click(button) { await act(async () => { button.click(); }); },
    async event(element, event) { await act(async () => { element.dispatchEvent(event); }); return event; },
    async cleanup() {
      await act(async () => { root.unmount(); });
      dom.window.close();
      for (const [key, descriptor] of saved) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key]; }
    },
  };
}
