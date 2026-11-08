import {build} from 'esbuild';
import {mkdir,writeFile,readFile,rm} from 'node:fs/promises';
import {resolve} from 'node:path';
import {copyHostAssets,browserWorkers,browserOptions,bundleCore} from '@geospace/gis-core/build';
import {components} from '@geospace/gis-core/server';
const plugin=resolve(import.meta.dirname,'..');
await copyHostAssets(plugin+'/dist');
const pkg=JSON.parse(await readFile(plugin+'/package.json','utf8'));
await build({entryPoints:[plugin+'/src/host.mjs'],bundle:true,platform:'node',format:'esm',target:'node22',outfile:plugin+'/dist/host.js',packages:'external',plugins:[bundleCore()]});
async function displayMetadata(directory,title,description){
  await mkdir(plugin+'/dist/'+directory+'/locale',{recursive:true});
  for(const language of ['en','zh-cn'])await writeFile(plugin+'/dist/'+directory+'/locale/'+language+'.json',JSON.stringify({meta:{title,description}}));
}
await displayMetadata('','GeoSpace GIS','GIS工作台与可独立启停的分析、数据和助手组件');
await rm(plugin+'/dist/components',{recursive:true,force:true});
await mkdir(plugin+'/dist/components',{recursive:true});
for(const component of components){
  await displayMetadata('components/'+component.id,component.name,component.description);
  await build({stdin:{contents:'import {component} from "./src/native-component.mjs"; const plugin=component('+JSON.stringify(component.id)+'); export const {inject,meta,apply}=plugin;',resolveDir:plugin,sourcefile:'component-'+component.id+'.mjs'},bundle:true,platform:'node',format:'esm',target:'node22',outfile:plugin+'/dist/components/'+component.id+'.js',packages:'external',plugins:[bundleCore()]});
}
const result=await build({entryPoints:[plugin+'/src/client.tsx'],bundle:true,write:false,format:'cjs',platform:'browser',target:'es2022',jsx:'automatic',external:['react','react/jsx-runtime','react-dom','react-dom/client'],...browserOptions(),plugins:[await browserWorkers()],define:{'process.env.NODE_ENV':'"production"'}});
const wrapper='window.__ModuleLoader__.load({id:'+JSON.stringify(pkg.name)+',factory(require){const module={exports:{}};let exports=module.exports;'+result.outputFiles[0].text+';return module.exports;}});';
await writeFile(plugin+'/dist/client.js',wrapper);
console.log('Built DSH adapter with shared GIS core');
