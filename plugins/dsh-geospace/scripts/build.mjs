import { build } from 'esbuild';
import { mkdir, writeFile, readFile } from 'node:fs/promises';
const pkg = JSON.parse(await readFile(new URL('../package.json', import.meta.url), 'utf8'));
await mkdir(new URL('../dist', import.meta.url), { recursive: true });
await build({ entryPoints: ['src/host.mjs'], bundle: true, platform: 'node', format: 'esm', target: 'node22', outfile: 'dist/host.js', packages: 'external' });
const result = await build({ entryPoints: ['src/client.tsx'], bundle: true, write: false, format: 'cjs', platform: 'browser', target: 'es2022', jsx: 'automatic', external: ['react', 'react/jsx-runtime', 'react-dom', 'react-dom/client'], loader: { '.css': 'text' }, define: { 'process.env.NODE_ENV': '"production"' } });
const wrapper = 'window.__ModuleLoader__.load({id:' + JSON.stringify(pkg.name) + ',factory(require){const module={exports:{}};let exports=module.exports;' + result.outputFiles[0].text + ';return module.exports;}});';
await writeFile(new URL('../dist/client.js', import.meta.url), wrapper);
console.log('Built Host and shared-React DSH client plugin');
