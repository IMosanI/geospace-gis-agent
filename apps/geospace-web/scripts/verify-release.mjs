// Run after build. Exercise only the delivered app and production dependencies,
// outside the repository, where local core/plugin source links cannot resolve.
import assert from 'node:assert/strict';
import {cp,mkdtemp,rm,access} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {spawn} from 'node:child_process';
import {createServer} from 'node:http';
import {wasmAssetRoute} from '@geospace/gis-core/server';
const source=fileURLToPath(new URL('../',import.meta.url));
const directory=await mkdtemp(join(tmpdir(),'geospace-web-release-'));
const backend=createServer((req,res)=>{
  res.writeHead(200,{'content-type':'application/json'});
  res.end(JSON.stringify(req.url==='/v1/system/status'?{service:'geospace-gis',service_version:'test',protocol_version:1,ready:true,features:['projects','persistent_tasks','model_builder','tool_search','system_status','project_sources','project_references']}:{revision:1}));
});
let app;
try{
  for(const name of ['dist','package.json','package-lock.json'])await cp(join(source,name),join(directory,name),{recursive:true});
  await new Promise((resolve,reject)=>{
    const child=spawn(process.platform==='win32'?'npm.cmd':'npm',['ci','--omit=dev','--offline','--ignore-scripts','--no-audit','--no-fund'],{cwd:directory,stdio:'inherit',shell:process.platform==='win32',windowsHide:true});
    child.once('error',reject);child.once('exit',code=>code===0?resolve():reject(new Error('production dependency install failed: '+code)));
  });
  await assert.rejects(access(join(directory,'node_modules/@geospace/gis-core')));
  await new Promise(resolve=>backend.listen(0,'127.0.0.1',resolve));
  const {startApp}=await import(pathToFileURL(join(directory,'dist/server.mjs')));
  app=await startApp({port:0,home:join(directory,'data'),backendUrl:'http://127.0.0.1:'+backend.address().port});
  const index=await fetch(app.origin+'/');assert.equal(index.status,200);assert.match(await index.text(),/GeoSpace/);
  const status=await (await fetch(app.origin+'/api/geospace/status')).json();assert.equal(status.state,'ready');
  const wasm=await fetch(app.origin+wasmAssetRoute().path);assert.equal(wasm.status,200);assert.equal(wasm.headers.get('content-type'),'application/wasm');assert.ok((await wasm.arrayBuffer()).byteLength>100000);
  console.log('Relocated Web release starts, diagnoses GIS and serves pinned WASM without core or plugin source.');
}finally{
  await app?.close();backend.closeAllConnections();await new Promise(resolve=>backend.close(resolve));
  await rm(directory,{recursive:true,force:true});
}
