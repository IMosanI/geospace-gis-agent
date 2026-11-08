import test from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'esbuild';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {browserOptions} from '../scripts/browser-options.mjs';
import {browserWorkers} from '@geospace/gis-core/build';
const app=fileURLToPath(new URL('../',import.meta.url)).replace(/\/$/,'');

test('production CSS loader lets the shared raster editor render its embedded style and real band controls',async()=>{
 const options=browserOptions(app);delete options.alias;
 const result=await build({...options,stdin:{contents:'export {RasterStyleEditor} from "@geospace/gis-core/workbench";',resolveDir:app,loader:'tsx'},plugins:[await browserWorkers()],bundle:true,write:false,format:'cjs',platform:'node',jsx:'automatic',external:['react','react/jsx-runtime','react-dom','react-dom/client']});
 const module={exports:{}};
 new Function('require','module','exports',result.outputFiles[0].text)(createRequire(import.meta.url),module,module.exports);
 const Editor=module.exports.RasterStyleEditor;
 const descriptor={id:'actual-rgb',count:3,bands:[1,2,3].map(index=>({index,name:'Band '+index}))};
 const original=renderToStaticMarkup(React.createElement(Editor,{descriptor,opacity:1,onChange(){}}));
 assert.match(original,/<style>.*gs-raster-style/s);assert.match(original,/RGB 组合/);
 const rgb=renderToStaticMarkup(React.createElement(Editor,{descriptor,opacity:1,value:{mode:'rgb',red:3,green:2,blue:1,stretch:'minmax',gamma:1},onChange(){}}));
 assert.match(rgb,/红色通道/);assert.match(rgb,/绿色通道/);assert.match(rgb,/蓝色通道/);
});
