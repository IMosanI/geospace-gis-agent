import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {mkdtemp,readFile,rm,stat} from 'node:fs/promises';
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
   res.end(JSON.stringify({data:[{id:'local-v2',context_length:258624},{id:'local-v1',context_window:1000000},{id:'local-v2'},{id:9},{}]}));return;
  }
  if(req.url==='/redirect/models'){res.writeHead(302,{Location:'/v1/models'}).end();return;}
  if(!req.url.endsWith('/chat/completions')){
   res.setHeader('Content-Type','application/json');
   res.end(JSON.stringify(req.url.endsWith('/context')?{id:'sample',name:'Sample',revision:1,layers:[]}:{}));
   return;
  }
  const body=JSON.parse(await Array.fromAsync(req).then(parts=>Buffer.concat(parts).toString()));
  requests.push({model:body.model,...(body.reasoning_effort?{effort:body.reasoning_effort}:{}),authenticated:req.headers.authorization===`Bearer ${credential}`});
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
 const patch=fields=>fetch(path,options('PATCH',{provider:'mock',model:'local-v1',...fields}));
 for(const invalid of [{reasoningEffort:'invalid'},{contextWindow:32},{model:'old'},{contextWindow:-10}]){
   assert.equal((await patch(invalid)).status,400);
 }
 for(const level of ['high','medium','low',null]){
   const response=await patch({reasoningEffort:level,contextWindow:65536});
   assert.equal(response.status,200,await response.text());
   await app.agent.send(session,'OK');await session.agent.whenIdle();
   const snapshot=app.agent.snapshot(session);
   assert.equal(snapshot.reasoningEffort,level);
   assert.equal(snapshot.resolvedWindow,65536);
   assert.equal(requests.at(-1).effort,level??undefined);
 }
 const stored=JSON.parse(await readFile(join(home,'model.json'),'utf8'));
 assert.deepEqual(stored.providers.mock.models,[{id:'local-v1',contextWindow:65536}]);
 const native=await patch({contextWindow:null});
 assert.equal(native.status,200);
 assert.equal((await native.json()).providers.mock.models[0].nativeWindow,1000000);
 await app.agent.send(session,'OK');await session.agent.whenIdle();
 assert.equal(app.agent.snapshot(session).contextWindow,null);
 assert.equal(app.agent.snapshot(session).resolvedWindow,1000000);
 assert.equal(app.agent.snapshot(session).nativeWindow,1000000);
});

test('direct API key encrypts at rest, never echoes or leaks to model.json/env, and survives restart',async t=>{
 const home=await mkdtemp(join(tmpdir(),'geospace-direct-key-'));
 const directKey='sk-direct-secret-123456789';
 const fallbackKey='sk-fallback-env-987654321';
 const previousFallback=process.env.GEOSPACE_FALLBACK_KEY;
 delete process.env.GEOSPACE_FALLBACK_KEY;
 const authSeen=[],catalogAuth=[];
 const server=createServer(async(req,res)=>{
  if(req.url==='/v1/models'){
   catalogAuth.push(req.headers.authorization||null);
   res.setHeader('Content-Type','application/json');
   res.end(JSON.stringify({data:[{id:'direct-v1'},{id:'direct-v2'}]}));
   return;
  }
  if(!req.url.endsWith('/chat/completions')){
   res.setHeader('Content-Type','application/json');
   res.end(JSON.stringify(req.url.endsWith('/context')?{id:'sample',name:'Sample',revision:1,layers:[]}:{}));
   return;
  }
  authSeen.push(req.headers.authorization||null);
  const body=JSON.parse(await Array.fromAsync(req).then(parts=>Buffer.concat(parts).toString()));
  res.setHeader('Content-Type','text/event-stream');
  const chunk={id:'direct',object:'chat.completion.chunk',created:1,model:body.model};
  res.write('data: '+JSON.stringify({...chunk,choices:[{index:0,delta:{role:'assistant',content:'OK'},finish_reason:null}]})+'\n\n');
  res.write('data: '+JSON.stringify({...chunk,choices:[{index:0,delta:{},finish_reason:'stop'}]})+'\n\n');
  res.end('data: [DONE]\n\n');
 });
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const origin='http://127.0.0.1:'+server.address().port;
 let app=await startApp({port:0,home,backendUrl:origin});
 t.after(async()=>{
  if(previousFallback===undefined)delete process.env.GEOSPACE_FALLBACK_KEY;else process.env.GEOSPACE_FALLBACK_KEY=previousFallback;
  await app?.close();
  server.closeAllConnections();
  await new Promise(resolve=>server.close(resolve));
  await rm(home,{recursive:true,force:true});
 });
 const configPath=app.origin+'/api/app/model-config';
 const opts=(method,body)=>({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 const baseConfig={
  provider:'direct',
  model:'direct-v1',
  maxTokens:32,
  providers:{direct:{api:'openai-completions',baseURL:origin+'/v1',models:[{id:'direct-v1',contextWindow:4096}]}},
 };

 // 1. Malformed direct keys are rejected without echoing rejected text.
 for(const bad of ['sk-bad key','sk-bad\r\nX-Inject: 1']){
  const badRes=await fetch(configPath,opts('PUT',{...baseConfig,providers:{direct:{...baseConfig.providers.direct,apiKey:bad}}}));
  assert.equal(badRes.status,400);
  const badText=await badRes.text();
  assert.ok(!badText.includes('sk-bad'));
 }

 // 2. Unsaved draft key works for discovery and test without touching disk or process.env.
 const draftModels=await fetch(configPath+'/models',opts('POST',{api:'openai-completions',baseURL:origin+'/v1/',apiKey:directKey}));
 assert.equal(draftModels.status,200);
 assert.deepEqual(await draftModels.json(),{models:['direct-v1','direct-v2']});
 const draftProbe=await fetch(configPath+'/test',opts('POST',{...baseConfig,providers:{direct:{...baseConfig.providers.direct,apiKey:directKey}}}));
 assert.equal(draftProbe.status,200);
 assert.deepEqual(catalogAuth,[`Bearer ${directKey}`]);
 assert.deepEqual(authSeen,[`Bearer ${directKey}`]);
 await assert.rejects(stat(join(home,'credentials.enc.json')),{code:'ENOENT'});
 await assert.rejects(stat(join(home,'.credentials.key')),{code:'ENOENT'});
 assert.ok(!Object.values(process.env).includes(directKey));

 // 3. Saving encrypts key at rest (0600), keeps model.json/HTTP/env clean, and authenticates agent.
 const saveRes=await fetch(configPath,opts('PUT',{...baseConfig,providers:{direct:{...baseConfig.providers.direct,apiKey:`  ${directKey}  `}}}));
 const saveText=await saveRes.text();
 assert.equal(saveRes.status,200,saveText);
 assert.ok(!saveText.includes(directKey));
 const saveJson=JSON.parse(saveText);
 assert.equal(saveJson.providers.direct.apiKeyPresent,true);
 assert.equal(saveJson.providers.direct.apiKeySource,'stored');
 assert.equal(saveJson.providers.direct.apiKeyHint,'sk-••••6789');

 const modelFile=await readFile(join(home,'model.json'),'utf8');
 assert.ok(!modelFile.includes(directKey));
 assert.ok(!modelFile.includes('apiKey'));
 assert.ok(!modelFile.includes('clearApiKey'));
 assert.deepEqual(JSON.parse(modelFile),baseConfig);

 const keyStat=await stat(join(home,'.credentials.key'));
 const vaultStat=await stat(join(home,'credentials.enc.json'));
 assert.equal(keyStat.mode&0o777,0o600);
 assert.equal(vaultStat.mode&0o777,0o600);
 const vaultText=await readFile(join(home,'credentials.enc.json'),'utf8');
 assert.ok(!vaultText.includes(directKey));
 assert.ok(!Object.values(process.env).includes(directKey));

 const session=await app.agent.open('sample');
 await app.agent.send(session,'Hello');
 await session.agent.whenIdle();
 assert.equal(authSeen.at(-1),`Bearer ${directKey}`);
 assert.equal(app.agent.snapshot(session).messages.at(-1).text,'OK');

 // Subsequent /models request without raw key reads from encrypted store by providerId.
 const savedModels=await fetch(configPath+'/models',opts('POST',{providerId:'direct',api:'openai-completions',baseURL:origin+'/v1/'}));
 assert.equal(savedModels.status,200);
 assert.equal(catalogAuth.at(-1),`Bearer ${directKey}`);

 // 4. Updating unrelated fields with omitted/empty apiKey preserves stored key.
 const keepRes=await fetch(configPath,opts('PUT',{...baseConfig,maxTokens:64}));
 const keepJson=await keepRes.json();
 assert.equal(keepRes.status,200);
 assert.equal(keepJson.providers.direct.apiKeySource,'stored');
 const keepProbe=await fetch(configPath+'/test',opts('POST',{...baseConfig,maxTokens:64}));
 assert.equal(keepProbe.status,200);
 assert.equal(authSeen.at(-1),`Bearer ${directKey}`);

 // 5. Restart preserves encrypted secret cleanly without plaintext exposure.
 await app.close();
 app=await startApp({port:0,home,backendUrl:origin});
 const restartPath=app.origin+'/api/app/model-config';
 const getRes=await fetch(restartPath);
 const getText=await getRes.text();
 assert.equal(getRes.status,200);
 assert.ok(!getText.includes(directKey));
 assert.equal(JSON.parse(getText).providers.direct.apiKeySource,'stored');
 const restartProbe=await fetch(restartPath+'/test',opts('POST',{...baseConfig,maxTokens:64}));
 assert.equal(restartProbe.status,200);
 assert.equal(authSeen.at(-1),`Bearer ${directKey}`);
 const session2=await app.agent.open('sample');
 await app.agent.send(session2,'After restart');
 await session2.agent.whenIdle();
 assert.equal(authSeen.at(-1),`Bearer ${directKey}`);

 // 6. Stored direct key takes priority over apiKeyEnv; clearApiKey falls back to env and cleans vault.
 process.env.GEOSPACE_FALLBACK_KEY=fallbackKey;
 const withEnvConfig={...baseConfig,providers:{direct:{...baseConfig.providers.direct,apiKeyEnv:'GEOSPACE_FALLBACK_KEY'}}};
 const precRes=await fetch(restartPath,opts('PUT',withEnvConfig));
 assert.equal((await precRes.json()).providers.direct.apiKeySource,'stored');
 const precProbe=await fetch(restartPath+'/test',opts('POST',withEnvConfig));
 assert.equal(precProbe.status,200);
 assert.equal(authSeen.at(-1),`Bearer ${directKey}`);

 const clearRes=await fetch(restartPath,opts('PUT',{...baseConfig,providers:{direct:{...withEnvConfig.providers.direct,clearApiKey:true}}}));
 const clearJson=await clearRes.json();
 assert.equal(clearRes.status,200);
 assert.equal(clearJson.providers.direct.apiKeySource,'env');
 assert.equal(clearJson.providers.direct.apiKeyHint,undefined);
 await assert.rejects(stat(join(home,'credentials.enc.json')),{code:'ENOENT'});
 const envProbe=await fetch(restartPath+'/test',opts('POST',withEnvConfig));
 assert.equal(envProbe.status,200);
 assert.equal(authSeen.at(-1),`Bearer ${fallbackKey}`);

 // 7. Removing a provider deletes its stored secret and removes empty vault.
 delete process.env.GEOSPACE_FALLBACK_KEY;
 const reSave=await fetch(restartPath,opts('PUT',{...baseConfig,providers:{direct:{...baseConfig.providers.direct,apiKey:directKey}}}));
 assert.equal(reSave.status,200);
 await stat(join(home,'credentials.enc.json'));
 const removeRes=await fetch(restartPath,opts('PUT',{provider:'',model:'',maxTokens:null,providers:{}}));
 assert.equal(removeRes.status,200);
 await assert.rejects(stat(join(home,'credentials.enc.json')),{code:'ENOENT'});
});
