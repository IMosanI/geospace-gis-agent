import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile,readdir} from 'node:fs/promises';
import {clientFor,registerCore,createManagedRuntime,CORE_VERSION} from '@geospace/gis-core/server';
import {registerAssistant} from '@geospace/gis-core/agent';
import {withDeadline} from '@geospace/gis-core/client';

test('public host, client and Agent contracts load independently of a DSH host',()=>{
 for(const value of [clientFor,registerCore,createManagedRuntime,registerAssistant,withDeadline])assert.equal(typeof value,'function');
 assert.equal(CORE_VERSION,'0.1.0');
 assert.throws(()=>import.meta.resolve('@geospace/gis-core/src/gateway.mjs'),{code:'ERR_PACKAGE_PATH_NOT_EXPORTED'});
});

test('the shipped contract snapshots exactly match the GIS service',async()=>{
 for(const name of await readdir(new URL('../contracts/',import.meta.url))){
  const [core,backend]=await Promise.all([readFile(new URL('../contracts/'+name,import.meta.url),'utf8'),readFile(new URL('../../../backend/app/'+name,import.meta.url),'utf8')]);
  assert.deepEqual(JSON.parse(core),JSON.parse(backend),name+' changed: synchronize the core contract before release');
 }
});

test('shared production sources have no imports into either host or the repository backend',async()=>{
 async function inspect(directory){
  for(const entry of await readdir(directory,{withFileTypes:true})){
   const path=new URL(entry.name+(entry.isDirectory()?'/':''),directory);
   if(entry.isDirectory())await inspect(path);
   else if(/\.(mjs|ts|tsx)$/.test(entry.name)){
    const source=await readFile(path,'utf8');
    assert.doesNotMatch(source,/(?:from\s*|import\s*\(|new URL\s*\()\s*['"][^'"]*(?:plugins\/|apps\/|backend\/|@deepseek-ai\/)/,path.pathname);
   }
  }
 }
 await inspect(new URL('../src/',import.meta.url));
});
