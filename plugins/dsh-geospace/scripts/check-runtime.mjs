import {readdir,readFile} from 'node:fs/promises';
const root=new URL('../dist/runtime/',import.meta.url);
const platforms=await readdir(root).catch(()=>[]);
if(!platforms.length)throw new Error('Build a bundled runtime before packing this full release.');
for(const platform of platforms){const manifest=JSON.parse(await readFile(new URL(platform+'/manifest.json',root),'utf8'));if(manifest.development||manifest.platform!==platform)throw new Error('Development or mismatched runtime cannot be released.');}
