import { build } from 'esbuild';
import { mkdir, writeFile, readFile, copyFile, rm } from 'node:fs/promises';
import { createHash } from 'node:crypto';
const engine=JSON.parse(await readFile(new URL('../../../backend/app/browser_wasm_contract.json',import.meta.url),'utf8'));
const wasm=await readFile(new URL('../node_modules/geolibre-wasm/geolibre-cli.wasm',import.meta.url));
if(wasm.length!==engine.asset.bytes||createHash('sha256').update(wasm).digest('hex')!==engine.asset.sha256)throw new Error('WASM dependency does not match pinned contract');
await mkdir(new URL('../dist/engines',import.meta.url),{recursive:true});
await copyFile(new URL('../node_modules/geolibre-wasm/geolibre-cli.wasm',import.meta.url),new URL('../dist/engines/'+engine.asset.file,import.meta.url));
await mkdir(new URL('../dist/skills/geoagent',import.meta.url),{recursive:true});
await copyFile(new URL('../src/skills/geoagent/SKILL.md',import.meta.url),new URL('../dist/skills/geoagent/SKILL.md',import.meta.url));
const pkg = JSON.parse(await readFile(new URL('../package.json', import.meta.url), 'utf8'));
await mkdir(new URL('../dist', import.meta.url), { recursive: true });
await build({ entryPoints: ['src/host.mjs'], bundle: true, platform: 'node', format: 'esm', target: 'node22', outfile: 'dist/host.js', packages: 'external' });
const components=JSON.parse(await readFile(new URL('../../../backend/app/native_component_contract.json',import.meta.url),'utf8'));
async function displayMetadata(directory,title,description){
  await mkdir(new URL('../dist/'+directory+'/locale',import.meta.url),{recursive:true});
  for(const language of ['en','zh-cn'])await writeFile(new URL('../dist/'+directory+'/locale/'+language+'.json',import.meta.url),JSON.stringify({meta:{title,description}}));
}
await displayMetadata('','GeoSpace GIS','GIS工作台与可独立启停的分析、数据和助手组件');
await rm(new URL('../dist/components',import.meta.url),{recursive:true,force:true});
await mkdir(new URL('../dist/components',import.meta.url),{recursive:true});
for(const component of components){
  await displayMetadata('components/'+component.id,component.name,component.description);
  await build({stdin:{contents:'import {component} from "./src/native-component.mjs"; const plugin=component('+JSON.stringify(component.id)+'); export const {inject,meta,apply}=plugin;',resolveDir:process.cwd(),sourcefile:'component-'+component.id+'.mjs'},bundle:true,platform:'node',format:'esm',target:'node22',outfile:'dist/components/'+component.id+'.js',packages:'external'});
}
const worker=await build({entryPoints:['node_modules/maplibre-gl/dist/maplibre-gl-worker.mjs'],bundle:true,write:false,minify:true,format:'iife',platform:'browser',target:'es2022'});
const workerSource=worker.outputFiles[0].text;
const vectorWorker=await build({entryPoints:['src/processing/worker.mjs'],bundle:true,write:false,minify:true,format:'iife',platform:'browser',target:'es2022'});
const vectorWorkerSource=vectorWorker.outputFiles[0].text;
const wasmWorker=await build({entryPoints:['src/processing/wasm-worker.mjs'],bundle:true,write:false,minify:true,format:'iife',platform:'browser',target:'es2022',define:{'import.meta.url':'"about:blank"'}});
const wasmWorkerSource=wasmWorker.outputFiles[0].text;
const rasterWorker=await build({entryPoints:['src/processing/raster-worker.mjs'],bundle:true,write:false,minify:true,format:'iife',platform:'browser',target:'es2022'});
const rasterWorkerSource=rasterWorker.outputFiles[0].text;
const result = await build({ entryPoints: ['src/client.tsx'], bundle: true, write: false, format: 'cjs', platform: 'browser', target: 'es2022', jsx: 'automatic', external: ['react', 'react/jsx-runtime', 'react-dom', 'react-dom/client'], plugins:[{name:'gis-workers',setup(b){b.onResolve({filter:/^geospace-(globe|browser|wasm|raster)-worker$/},args=>({path:args.path,namespace:'gis-worker'}));b.onLoad({filter:/.*/,namespace:'gis-worker'},args=>({contents:'export default '+JSON.stringify(args.path==='geospace-globe-worker'?workerSource:args.path==='geospace-wasm-worker'?wasmWorkerSource:args.path==='geospace-raster-worker'?rasterWorkerSource:vectorWorkerSource),loader:'js'}));}}], loader: { '.css': 'text' }, define: { 'process.env.NODE_ENV': '"production"' } });
const wrapper = 'window.__ModuleLoader__.load({id:' + JSON.stringify(pkg.name) + ',factory(require){const module={exports:{}};let exports=module.exports;' + result.outputFiles[0].text + ';return module.exports;}});';
await writeFile(new URL('../dist/client.js', import.meta.url), wrapper);
console.log('Built Host and shared-React DSH client plugin');
