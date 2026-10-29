import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer,request} from 'node:http';
import {mkdtemp,rm} from 'node:fs/promises';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {startApp} from '../src/server.mjs';

test('independent host serves GIS through bounded routes, checks origins, and persists coarse components',async()=>{
 const home=await mkdtemp(join(tmpdir(),'geospace-web-'));
 const backend=createServer((req,res)=>{res.setHeader('content-type','application/json');res.end(JSON.stringify(req.url.endsWith('/context')?{id:'one',name:'one',revision:1,layers:[]}:req.url==='/v1/projects'?[{id:'one',name:'one'}]:{}));});
 await new Promise(resolve=>backend.listen(0,'127.0.0.1',resolve));
 const options={port:0,home,backendUrl:'http://127.0.0.1:'+backend.address().port};
 let app=await startApp(options);
 try {
  const cross=await fetch(app.origin+'/api/app/components',{headers:{origin:'https://other.example'}});assert.equal(cross.status,403);
  const badHost=await new Promise(resolve=>{const req=request(app.origin+'/api/app/components',{headers:{host:'other.example'}},res=>{res.resume();res.on('end',()=>resolve(res.statusCode));});req.end();});assert.equal(badHost,403);
  const proxy=await fetch(app.origin+'/api/geospace/request',{method:'POST',body:JSON.stringify({path:'/v1/projects'})});assert.equal((await proxy.json()).data[0].id,'one');
  const invalid=await fetch(app.origin+'/api/geospace/request',{method:'POST',body:JSON.stringify({path:'/etc/passwd'})});assert.equal(invalid.status,400);
  const change=await fetch(app.origin+'/api/app/components',{method:'POST',body:JSON.stringify({id:'assistant',enabled:false})});assert.equal(change.status,200);
  const denied=await fetch(app.origin+'/api/agent/projects/one');assert.equal(denied.status,400);assert.match((await denied.json()).error,/停用/);
  await app.close();app=await startApp(options);
  const saved=await (await fetch(app.origin+'/api/app/components')).json();assert.equal(saved.components.find(c=>c.id==='assistant').enabled,false);
 } finally {await app.close();await new Promise(resolve=>backend.close(resolve));await rm(home,{recursive:true,force:true});}
});
