import {build} from 'esbuild';
import {browserOptions} from './browser-options.mjs';
import {mkdir,readFile,writeFile,copyFile} from 'node:fs/promises';
import {resolve} from 'node:path';
const root=resolve(import.meta.dirname,'../../..'),app=resolve(root,'apps/geospace-web'),plugin=resolve(root,'plugins/dsh-geospace');
await mkdir(app+'/dist/public',{recursive:true});await mkdir(app+'/dist/skills/geoagent',{recursive:true});await mkdir(app+'/dist/engines',{recursive:true});
const contract=JSON.parse(await readFile(root+'/backend/app/browser_wasm_contract.json','utf8'));
await copyFile(plugin+'/dist/engines/'+contract.asset.file,app+'/dist/engines/'+contract.asset.file);
await copyFile(plugin+'/src/skills/geoagent/SKILL.md',app+'/dist/skills/geoagent/SKILL.md');
const workers={};
for(const [name,path] of Object.entries({globe:'node_modules/maplibre-gl/dist/maplibre-gl-worker.mjs',browser:'src/processing/worker.mjs',wasm:'src/processing/wasm-worker.mjs',raster:'src/processing/raster-worker.mjs'})){
 const out=await build({entryPoints:[plugin+'/'+path],bundle:true,write:false,minify:true,format:'iife',platform:'browser',target:'es2022',define:{'import.meta.url':'"about:blank"'}});workers['geospace-'+name+'-worker']=out.outputFiles[0].text;
}
const css=['node_modules/ol/ol.css','node_modules/maplibre-gl/dist/maplibre-gl.css','src/workbench/styles.css','src/workbench/layout.css','src/workbench/floatingWindow.css','src/workbench/modelBuilder/modelBuilder.css','src/workbench/assistant.css','src/workbench/stac.css','src/workbench/python-gis.css'];
const combined=(await Promise.all(css.map(f=>readFile(plugin+'/'+f,'utf8')))).join('\n');await writeFile(app+'/dist/public/workbench.css',combined);
await build({entryPoints:[app+'/src/entry.tsx'],bundle:true,minify:true,format:'esm',platform:'browser',target:'es2022',jsx:'automatic',outfile:app+'/dist/public/app.js',...browserOptions(app),plugins:[{name:'gis-workers',setup(b){b.onResolve({filter:/^geospace-(globe|browser|wasm|raster)-worker$/},a=>({path:a.path,namespace:'gis-worker'}));b.onLoad({filter:/.*/,namespace:'gis-worker'},a=>({contents:'export default '+JSON.stringify(workers[a.path]),loader:'js'}));}}]});
await build({entryPoints:[app+'/src/server.mjs'],bundle:true,platform:'node',format:'esm',target:'node22',packages:'external',outfile:app+'/dist/server.mjs'});
await copyFile(app+'/src/standalone.css',app+'/dist/public/app.css');
await writeFile(app+'/dist/public/index.html','<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GeoSpace · GIS工作台</title><link rel="stylesheet" href="/workbench.css"><link rel="stylesheet" href="/app.css"></head><body><div id="root"></div><script type="module" src="/app.js"></script></body></html>');
console.log('Built independent GeoSpace Web and Agent host');
