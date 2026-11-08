import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {LlmAdapter} from '@deepseek-ai/dsh-llm';
import {startApp} from '../src/server.mjs';
import {applyChatUpdate} from '../src/chat-state.mjs';

function packets(response){
 const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';
 return async()=>{
  while(true){
   const boundary=buffer.indexOf('\n\n');
   if(boundary>=0){const block=buffer.slice(0,boundary);buffer=buffer.slice(boundary+2);const data=block.split('\n').find(line=>line.startsWith('data: '));if(data)return JSON.parse(data.slice(6));continue;}
   const {value,done}=await reader.read();if(done)throw new Error('stream ended before update');buffer+=decoder.decode(value,{stream:true});
  }
 };
}
test('SSE sends a snapshot then cursor deltas; reconnect resumes messages and POST acknowledgements contain no history',async()=>{
 const home=await mkdtemp(join(tmpdir(),'geospace-sse-')),backend=createServer((req,res)=>{res.setHeader('content-type','application/json');res.end(JSON.stringify(req.url.endsWith('/context')?{id:'one',name:'one',revision:1,layers:[]}:{}));});
 await new Promise(resolve=>backend.listen(0,'127.0.0.1',resolve));
 const app=await startApp({port:0,home,backendUrl:'http://127.0.0.1:'+backend.address().port,modelConfig:{provider:'test',model:'echo'}});
 const abort=new AbortController(),reconnect=new AbortController();
 try{
  class Echo extends LlmAdapter{async *stream(){yield {type:'text-delta',index:0,text:'已'};yield {type:'text-delta',index:0,text:'核验'};yield {type:'finish',reason:{kind:'stop'}};}}
  app.agent.root.llm.registerAdapter(['test'],new Echo());
  const response=await fetch(app.origin+'/api/agent/projects/one/events',{signal:AbortSignal.any([abort.signal,AbortSignal.timeout(5000)])});
  const next=packets(response);let state=await next();assert.equal(state.kind,'snapshot');const initial=state;
  const sent=await (await fetch(app.origin+'/api/agent/projects/one/send',{method:'POST',body:JSON.stringify({text:'核验数据'})})).json();assert.deepEqual(sent,{accepted:true});
  for(let count=0;count<30;count++){
   const update=await next();assert.equal(update.kind,'delta');assert.equal(update.messages,undefined);state=applyChatUpdate(state,update);assert.ok(state);
   if(state.status==='idle'&&state.messages.some(row=>row.role==='assistant'))break;
  }
  assert.equal(state.messages.at(-1).text,'已核验');assert.equal(state.partial,'');abort.abort();
  const resumed=await fetch(app.origin+'/api/agent/projects/one/events',{headers:{'Last-Event-ID':initial.cursor},signal:AbortSignal.any([reconnect.signal,AbortSignal.timeout(5000)])});
  const delta=await packets(resumed)();assert.equal(delta.kind,'delta');const restored=applyChatUpdate(initial,delta);
  assert.deepEqual(restored.messages,state.messages);assert.equal(restored.cursor,state.cursor);
  reconnect.abort();
 }finally{abort.abort();reconnect.abort();await app.close();backend.closeAllConnections();await new Promise(resolve=>backend.close(resolve));await rm(home,{recursive:true,force:true});}
});
