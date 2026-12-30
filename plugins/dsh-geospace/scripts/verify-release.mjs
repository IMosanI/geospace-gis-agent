import assert from 'node:assert/strict';
import {cp,mkdtemp,rm,access} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,relative} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {spawn,spawnSync} from 'node:child_process';
import {createServer} from 'node:http';
const source=fileURLToPath(new URL('../',import.meta.url));
const directory=await mkdtemp(join(tmpdir(),'geospace-dsh-release-'));
const backend=createServer((req,res)=>{res.writeHead(200,{'content-type':'application/json'});res.end('{}');});
const disposers=[];
const packed=spawnSync(process.platform==='win32'?'npm.cmd':'npm',['pack','--dry-run','--json'],{cwd:source,encoding:'utf8',shell:process.platform==='win32'});
assert.equal(packed.status,0,packed.stderr);
const entries=JSON.parse(packed.stdout)[0].files;assert.ok(entries.length>0);assert.ok(!entries.some(file=>file.path.startsWith('dist/runtime/')),'Light plugin must exclude every Python runtime');

try{
  await cp(join(source,'dist'),join(directory,'dist'),{recursive:true,filter:path=>!relative(join(source,'dist'),path).split(/[\\/]/).includes('runtime')});
  for(const name of ['package.json','package-lock.json'])await cp(join(source,name),join(directory,name));
  await new Promise((resolve,reject)=>{
    const child=spawn(process.platform==='win32'?'npm.cmd':'npm',['ci','--omit=dev','--offline','--ignore-scripts','--no-audit','--no-fund'],{cwd:directory,stdio:'inherit',shell:process.platform==='win32',windowsHide:true});
    child.once('error',reject);child.once('exit',code=>code===0?resolve():reject(new Error('production dependency install failed: '+code)));
  });
  await assert.rejects(access(join(directory,'node_modules/@geospace/gis-core')));
  await new Promise(resolve=>backend.listen(0,'127.0.0.1',resolve));
  const {apply}=await import(pathToFileURL(join(directory,'dist/host.js'))),routes=new Map(),tools=[],services={};
  const ctx={effect(fn){disposers.push(fn());},provide(name,value){services[name]=value;},connection:{fetch:{register:route=>routes.set(route.path,route)}}};
  await apply(ctx,{serviceMode:'external',backendUrl:'http://127.0.0.1:'+backend.address().port,workspaceRoot:join(directory,'workspaces')});
  const assistant=await import(pathToFileURL(join(directory,'dist/components/assistant.js')));
  assistant.apply({...ctx,...services,on(){},tools:{register:tool=>tools.push(tool)},systemPrompt:{context(){},section(){}},sessionController:{}});
  assert.equal(tools.length,13);
  assert.ok(tools.some(tool=>tool.name==='gis_vector'));
  const response=await routes.get('/api/geospace/engine').fetch(new Request('http://localhost/api/geospace/engine'));
  assert.equal(response.status,200);assert.ok((await response.arrayBuffer()).byteLength>100000);
  console.log('Relocated DSH host and assistant load and serve pinned WASM without core source.');
}finally{
  for(const dispose of disposers.reverse())if(typeof dispose==='function')await dispose();
  backend.closeAllConnections();await new Promise(resolve=>backend.close(resolve));
  await rm(directory,{recursive:true,force:true});
}
