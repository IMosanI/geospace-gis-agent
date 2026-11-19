import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {startApp} from '../src/server.mjs';

test('model settings persist, keep credentials server side and apply to an open session',async t=>{
 const home=await mkdtemp(join(tmpdir(),'geospace-model-config-'));
 const credential='local-test-credential';
 const previous=process.env.GEOSPACE_TEST_MODEL_KEY;
 process.env.GEOSPACE_TEST_MODEL_KEY=credential;
 const requests=[],catalogRequests=[];
 const server=createServer(async(req,res)=>{
  if(req.url==='/v1/models'){
   catalogRequests.push(req.headers.authorization);
   res.setHeader('Content-Type','application/json');
   res.end(JSON.stringify({data:[{id:'local-v2'},{id:'local-v1'},{id:'local-v2'},{id:9},{}]}));return;
  }
  if(req.url==='/redirect/models'){res.writeHead(302,{Location:'/v1/models'}).end();return;}
  if(!req.url.endsWith('/chat/completions')){
   res.setHeader('Content-Type','application/json');
   res.end(JSON.stringify(req.url.endsWith('/context')?{id:'sample',name:'Sample',revision:1,layers:[]}:{}));
   return;
  }
  const body=JSON.parse(await Array.fromAsync(req).then(parts=>Buffer.concat(parts).toString()));
  requests.push({model:body.model,authenticated:req.headers.authorization===`Bearer ${credential}`});
  res.setHeader('Content-Type','text/event-stream');
  const chunk={id:'local',object:'chat.completion.chunk',created:1,model:body.model};
  res.write('data: '+JSON.stringify({...chunk,choices:[{index:0,delta:{role:'assistant',content:'OK'},finish_reason:null}]})+'\n\n');
  res.write('data: '+JSON.stringify({...chunk,choices:[{index:0,delta:{},finish_reason:'stop'}]})+'\n\n');
  res.end('data: [DONE]\n\n');
 });
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const origin='http://127.0.0.1:'+server.address().port;
 const app=await startApp({port:0,home,backendUrl:origin});
 t.after(async()=>{
  if(previous===undefined)delete process.env.GEOSPACE_TEST_MODEL_KEY;else process.env.GEOSPACE_TEST_MODEL_KEY=previous;
  await app.close();server.closeAllConnections();await new Promise(resolve=>server.close(resolve));
  await rm(home,{recursive:true,force:true});
 });
 const path=app.origin+'/api/app/model-config';
 const config={provider:'mock',model:'local-v1',maxTokens:32,providers:{
  mock:{api:'openai-completions',baseURL:origin+'/v1',apiKeyEnv:'GEOSPACE_TEST_MODEL_KEY',models:[{id:'local-v1',contextWindow:4096}]}
 }};
 const options=(method,body)=>({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 const session=await app.agent.open('sample');
 assert.equal(app.agent.snapshot(session).configured,false);
 const invalid=await fetch(path,options('PUT',{...config,providers:{mock:{...config.providers.mock,baseURL:'https://user:secret@example.test'}}}));
 assert.equal(invalid.status,400);
 const crossOrigin=await fetch(path,{headers:{Origin:'https://example.test'}});
 assert.equal(crossOrigin.status,403);
 const modelPath=path+'/models',profile=config.providers.mock;
 const catalog=await fetch(modelPath,options('POST',{...profile,baseURL:origin+'/v1/'}));
 assert.equal(catalog.status,200);
 assert.deepEqual(await catalog.json(),{models:['local-v1','local-v2']});
 const keyless=await fetch(modelPath,options('POST',{api:profile.api,baseURL:profile.baseURL}));
 assert.equal(keyless.status,200);
 const blocked=await fetch(modelPath,options('POST',{...profile,baseURL:origin+'/redirect'}));
 assert.equal(blocked.status,400);
 assert.deepEqual(catalogRequests,[`Bearer ${credential}`,undefined]);
 assert.equal(app.agent.snapshot(session).configured,false);
 const saved=await fetch(path,options('PUT',config)),payload=await saved.text();
 assert.equal(saved.status,200,payload);
 assert.equal(JSON.parse(payload).providers.mock.apiKeyPresent,true);
 assert.ok(!payload.includes(credential));
 const file=await readFile(join(home,'model.json'),'utf8');
 assert.deepEqual(JSON.parse(file),config);assert.ok(!file.includes(credential));
 assert.equal(app.agent.snapshot(session).model,'local-v1');
 const probe=await fetch(path+'/test',options('POST',config)),result=await probe.json();
 assert.equal(probe.status,200,JSON.stringify(result));
 assert.equal(result.ok,true);
 await app.agent.send(session,'Hello');
 await session.agent.whenIdle();
 assert.deepEqual(requests,[{model:'local-v1',authenticated:true},{model:'local-v1',authenticated:true}]);
 assert.equal(app.agent.snapshot(session).messages.at(-1).text,'OK');
});
