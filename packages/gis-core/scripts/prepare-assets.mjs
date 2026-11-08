import {fileURLToPath} from 'node:url';
import {copyHostAssets} from './build.mjs';
await copyHostAssets(fileURLToPath(new URL('../dist/',import.meta.url)));
console.log('Prepared shared GIS assets');
