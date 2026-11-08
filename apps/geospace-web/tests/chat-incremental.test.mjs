import test from 'node:test';
import assert from 'node:assert/strict';
import {createChatProjection} from '../src/chat-projection.mjs';
import {applyChatUpdate} from '../src/chat-state.mjs';

const user=(seq,text)=>({seq,type:'user/message',data:{source:{kind:'user'},content:[{type:'text',text}]}});
test('streaming sends only new text, without replaying or reprojection of a long history',()=>{
 const projection=createChatProjection({session_id:'s',project_id:'p',status:'idle'});
 projection.seed(Array.from({length:1000},(_,id)=>user(id,'historical-row-'+id)));
 let state=projection.snapshot(),bytes=0;const original=state.messages;
 for(let i=0;i<500;i++){
  projection.append('字');const packet=projection.update(state.cursor);bytes+=JSON.stringify(packet).length;
  assert.equal(packet.kind,'delta');assert.equal(JSON.stringify(packet).includes('historical-row-'),false);
  state=applyChatUpdate(state,packet);
 }
 assert.equal(state.partial.length,500);assert.equal(state.messages,original);
 assert.ok(bytes<JSON.stringify(projection.snapshot()).length*10);
 projection.clearPartial();projection.event({seq:1000,type:'assistant/message',data:{message:{content:'done'}}});
 state=applyChatUpdate(state,projection.update(state.cursor));assert.equal(state.partial,'');assert.equal(state.messages.at(-1).text,'done');
});

test('tool updates replace one row, duplicate packets are idempotent and missing cursors resync',()=>{
 const projection=createChatProjection({session_id:'s',project_id:'p',status:'idle'},{limit:2});
 projection.event({seq:1,type:'tool/call',data:{callId:'c',name:'gis_run'}});
 let state=projection.snapshot(),oldCursor=state.cursor;
 projection.event({seq:2,type:'tool/result',data:{message:{toolCallId:'c',isError:true,content:'bad CRS'}}});
 const delta=projection.update(state.cursor),next=applyChatUpdate(state,delta);
 assert.equal(state.messages[0].status,'running');assert.equal(next.messages.length,1);assert.equal(next.messages[0].status,'failed');
 assert.equal(applyChatUpdate(next,delta),next);
 projection.append('a');projection.append('b');projection.append('c');
 assert.equal(projection.update(oldCursor).kind,'snapshot');
 assert.equal(applyChatUpdate(state,{...delta,base:'missing'}),null);
 const replacement=createChatProjection({session_id:'s',project_id:'p',status:'idle'}).snapshot();
 assert.equal(applyChatUpdate(next,replacement),replacement);
});
