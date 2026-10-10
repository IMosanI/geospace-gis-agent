import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {apply} from '../src/host.mjs';
async function fixture(t){
 const root=await mkdtemp(join(tmpdir(),'gis-context-'));let revision=1,reads=0,fail=false;const agents={session:{},other:{}};
 const server=createServer((_req,response)=>{reads++;response.setHeader('content-type','application/json');if(fail){response.writeHead(503);response.end(JSON.stringify({detail:'GIS unavailable'}));return;}response.end(JSON.stringify({id:'p',revision,layers:[{id:'layer'+revision}],connections:[]}));});await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 t.after(async()=>{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));await rm(root,{recursive:true,force:true});});
 const routes=[],contexts=[],handlers={};const ctx={tools:{register(){}},connection:{fetch:{register:r=>routes.push(r)}},systemPrompt:{section(){},context:value=>contexts.push(value)},sessionController:{resolveAgent:async id=>({agent:agents[id]})},on:(name,fn)=>handlers[name]=fn};
 apply(ctx,{backendUrl:'http://127.0.0.1:'+server.address().port,workspaceRoot:root});
 const bind=async(sessionId='session')=>{const response=await routes.find(r=>r.path==='/api/geospace/context').fetch(new Request('http://dsh.test/api/geospace/context',{method:'POST',body:JSON.stringify({project_id:'p',session_id:sessionId}),headers:{'content-type':'application/json'}}));assert.equal(response.status,200);};
 return {ctx,agents,handlers,contexts,bind,getReads:()=>reads,setRevision:value=>revision=value,fail:()=>fail=true};
}
test('each model assembly refreshes only its scoped GIS metadata before cooperative continuation',async t=>{
 const f=await fixture(t);await f.bind();const scope=f.agents.session;const cached=f.contexts[0].text({scope});assert.equal(JSON.parse(cached).revision,1);f.setRevision(2);
 const assembly={contexts:[{name:'other',text:'untouched'},{name:'geospace:project',text:cached}],sections:[],tools:[],variables:{}};let continued=false;
 const result=await f.handlers['system-prompt/assemble'](assembly,{scope},async()=>{continued=true;assert.equal(JSON.parse(assembly.contexts[1].text).revision,2);return assembly;});
 assert.equal(result,assembly);assert.ok(continued);assert.equal(assembly.contexts[0].text,'untouched');assert.equal(assembly.contexts.length,2);assert.deepEqual(JSON.parse(assembly.contexts[1].text).layers,[{id:'layer2'}]);
});
test('ordinary or suppressed-runtime-context sessions do not fetch or restore hidden GIS context',async t=>{
 const f=await fixture(t);await f.bind();const count=f.getReads();
 for(const scope of [undefined,{},f.agents.session]){
  const assembly={contexts:[]};await f.handlers['system-prompt/assemble'](assembly,{scope},async()=>assembly);assert.deepEqual(assembly.contexts,[]);
 }
 assert.equal(f.getReads(),count);assert.equal(f.contexts[0].text({scope:f.agents.other}),'');
});
test('unavailable fresh metadata prevents the model from consuming a stale GIS snapshot',async t=>{
 const f=await fixture(t);await f.bind();f.fail();let continued=false;
 const assembly={contexts:[{name:'geospace:project',text:f.contexts[0].text({scope:f.agents.session})}]};
 await assert.rejects(f.handlers['system-prompt/assemble'](assembly,{scope:f.agents.session},async()=>{continued=true;}),/unavailable/);assert.equal(continued,false);
});
