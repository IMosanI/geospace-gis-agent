import test from 'node:test';
import assert from 'node:assert/strict';
import {createProjectReferenceSource,createReferenceFeedback,openProjectReferences,restoreGisDraftReferences} from '../src/projectReferences.mjs';
import {referenceRoute} from '@geospace/gis-core/agent';
import {validateCall} from '@geospace/gis-core/server';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';
const productionVersion='sha256:'+('a'.repeat(64));
const ref={project_id:'p',type:'layer',id:'l',version:productionVersion,name:'河流',kind:'vector',resource:{kind:'dataset',id:'d',version:productionVersion},metadata:{crs:'EPSG:4326',feature_count:2}};
const signal=()=>new AbortController().signal;

test('native reference provider filters by label and serializes verified versioned metadata',async()=>{
 const calls=[];
 const source=createProjectReferenceSource(async(_url,options)=>{
  const body=JSON.parse(options.body);calls.push(body);return {ok:true,json:async()=>body.action==='list'?{references:[ref]}:{...ref,display_text:'引用图层：河流（R1）'}};
 });
 const session={sessionId:'s'},items=await source.candidates(session,{query:'河',signal:signal()});
 assert.equal(items.length,1);assert.equal(items[0].name,'河流');assert.equal(items[0].section,'当前工程 · 图层与文件');assert.equal(items[0].description,'矢量 · EPSG:4326 · 2 要素');
 const selected=source.onPick({candidate:items[0],session}).insert;
 assert.equal(selected.source,'geospace');assert.equal(selected.appearance,'file');
 const serialized=await source.codec.serialize(selected.ref,signal());
 assert.equal(serialized,'引用图层：河流（R1）');assert.ok(!serialized.includes('coordinates'));assert.ok(!serialized.includes('sha256'));
 assert.deepEqual(calls[1],{session_id:'s',action:'resolve',reference:{project_id:'p',type:'layer',id:'l',version:productionVersion}});
 assert.throws(()=>source.onPick({candidate:items[0],session:{sessionId:'foreign'}}),/其他会话/);
 assert.deepEqual(await source.candidates(session,{query:'absent',signal:signal()}),[]);
 assert.deepEqual(await source.candidates(session,{query:'',quoted:true,signal:signal()}),[]);
});

test('removed references block send and cancellation rejects stale candidates',async()=>{
 const source=createProjectReferenceSource(async()=>({ok:false,json:async()=>({error:'图层已移除'})}));
 await assert.rejects(source.codec.serialize(JSON.stringify({session_id:'s',project_id:'p',type:'layer',id:'l',version:'v'}),signal()),/图层已移除/);
 const abort=new AbortController();abort.abort();await assert.rejects(source.candidates({sessionId:'s'},{query:'',signal:abort.signal}));
 await assert.rejects(source.codec.serialize(JSON.stringify({session_id:'s',project_id:'p',type:'layer',id:'../bad',version:'v'}),signal()),/格式/);
});

test('programmatic reference picker uses explicit Session scope and revision-guarded selection',()=>{
 const scope={},span={start:7,end:7,draftRev:4};let picked;
 openProjectReferences({sessions:{scope:id=>{assert.equal(id,'s');return scope;}},inputTriggers:{sessionOf:actual=>{assert.equal(actual,scope);return {toggleSource:(name,hit)=>picked={name,hit}};}}},'s',{captureInsertion:()=>span});
 assert.equal(picked.name,'geospace');assert.equal(picked.hit.span,span);assert.equal(picked.hit.position,'inline');
 assert.throws(()=>openProjectReferences({sessions:{scope:()=>undefined}},'s',{}),/就绪/);
});

function hostFixture(){
 const agent={},bindings=new WeakMap([[agent,{projectId:'p'}]]),calls=[];
 const route=referenceRoute({sessionController:{resolveAgent:async id=>id==='s'?{agent}:{error:{message:'unknown'}}}}, {reply:async call=>{calls.push(call);return {status:200,data:call.method?ref:{references:[ref]}};}},bindings);
 const fetch=body=>route.fetch(new Request('http://host/api/geospace/references',{method:'POST',body:JSON.stringify(body)}));
 return {route,fetch,bindings,agent,calls};
}
test('Host references enforce Session-bound project and expose only exact resource routes',async()=>{
 const f=hostFixture();
 assert.equal((await f.fetch({session_id:'s',action:'list'})).status,200);
 const reference={project_id:'p',type:'layer',id:'l',version:productionVersion};
 assert.equal((await f.fetch({session_id:'s',action:'resolve',reference})).status,200);
 assert.equal([...f.bindings.get(f.agent).references.values()][0].reference.resource.id,'d');
 assert.equal(f.calls[1].path,'/v1/projects/p/references/resolve');
 for(const body of [{session_id:'missing',action:'list'},{session_id:'s',action:'resolve',reference:{...reference,project_id:'foreign'}},{session_id:'s',action:'resolve',reference:{...reference,id:'../bad'}},{session_id:'s',action:'list',reference},{session_id:'s',action:'list',project_id:'foreign'}])assert.equal((await f.fetch(body)).status,400);
 f.bindings.delete(f.agent);assert.deepEqual(await (await f.fetch({session_id:'s',action:'list'})).json(),{references:[],truncated:false});
 assert.equal((await f.fetch({session_id:'s',action:'resolve',reference})).status,409);
 for(const path of ['/v1/source-adapters','/v1/projects/p/sources','/v1/projects/p/references'])assert.doesNotThrow(()=>validateCall({path}));
 for(const path of ['/v1/projects/p/sources','/v1/projects/p/sources/s/import','/v1/projects/p/references/resolve'])assert.doesNotThrow(()=>validateCall({method:'POST',path,body:{}}));
 for(const path of ['/v1/sources','/v1/projects/p/sources/s/import?url=secret','/v1/projects/p/references?path=/tmp'])assert.throws(()=>validateCall({path}));
});

test('assistant reference action uses current Session and disables during submission',async t=>{
 const Scoped=await compileComponent(new URL('../src/workbench/GisAssistant.tsx',import.meta.url),'ScopedGisConversation');
 const v=await domHarness();t.after(()=>v.cleanup());const actions={},calls=[];
 const props={useSession:select=>select({running:false,removed:false}),useInput:select=>select({phase:'plain'}),inputActions:actions,sessionId:'s',onOpenFull:()=>{},onReference:(...args)=>calls.push(args),renderFactorySlot:()=>null};
 await v.render(React.createElement(Scoped,props));await v.click(v.container.querySelector('.gs-reference-toolbar button'));assert.deepEqual(calls,[['s',actions]]);
 await v.render(React.createElement(Scoped,{...props,useInput:select=>select({phase:'submitting'})}));assert.equal(v.container.querySelector('.gs-reference-toolbar button').disabled,true);
});
test('persistent reference errors are scoped to the owning composer and clear on reselection',async t=>{
 const Scoped=await compileComponent(new URL('../src/workbench/GisAssistant.tsx',import.meta.url),'ScopedGisConversation');
 const v=await domHarness();t.after(()=>v.cleanup());const feedback=createReferenceFeedback();
 const source=createProjectReferenceSource(async()=>({ok:false,json:async()=>({error:'引用的图层已移除，请重新选择'})}),feedback);
 const props={useSession:select=>select({}),sessionId:'s',onOpenFull:()=>{},renderFactorySlot:()=>null,subscribeReferenceError:feedback.subscribe};
 await v.render(React.createElement(Scoped,props));
 await assert.rejects(source.codec.serialize(JSON.stringify({session_id:'other',project_id:'p',type:'layer',id:'l',version:'v'}),signal()));assert.equal(v.container.querySelector('[role="alert"]'),null);
 const {act}=await import('./helpers/react-dom.mjs');
 await act(async()=>{await assert.rejects(source.codec.serialize(JSON.stringify({session_id:'s',project_id:'p',type:'layer',id:'l',version:'v'}),signal()));});
 assert.match(v.container.querySelector('[role="alert"]').textContent,/图层已移除/);
 await act(async()=>feedback.publish('s',''));assert.equal(v.container.querySelector('[role="alert"]'),null);
});
test('restored drafts use public span CAS, validate the receiving Session and respect existing composer blocks',async()=>{
 const encoded=JSON.stringify({session_id:'old-session',project_id:'p',type:'layer',id:'l',version:productionVersion}),draft='分析 @GIS('+encoded+') 的缓冲区';
 let block,captured;const changes=[];
 const ctx={sessions:{scope:id=>({bail:(subject,event,value)=>{assert.ok(subject);captured={id,event,value};return true;}})},conversation:{blocks:{storeFor:()=>({getSnapshot:()=>block}),set:(_id,value)=>{block=value;changes.push(value);}}}};
 const fetcher=async()=>({ok:true,json:async()=>({references:[ref]})});
 await restoreGisDraftReferences(ctx,'current-session',{draft,draftRev:9,phase:'plain',occurrences:[]},signal(),fetcher);
 assert.equal(captured.event,'slash/input-insert-reference');assert.equal(captured.value.reference.label,'河流');assert.equal(JSON.parse(captured.value.reference.ref).session_id,'current-session');assert.deepEqual(captured.value.span,{start:3,end:3+('@GIS('+encoded+')').length,draftRev:9});assert.equal(changes.length,2);assert.equal(block,undefined);
 const otherBlock={reason:'another plugin'};block=otherBlock;changes.length=0;
 await restoreGisDraftReferences(ctx,'current-session',{draft,draftRev:9,phase:'plain',occurrences:[]},signal(),fetcher);assert.equal(block,otherBlock);assert.equal(changes.length,0);
 captured=undefined;await restoreGisDraftReferences(ctx,'current-session',{draft,draftRev:9,phase:'plain',occurrences:[{source:'geospace',offset:3,ref:JSON.stringify({...JSON.parse(encoded),session_id:'current-session'})}]},signal(),fetcher);assert.equal(captured,undefined);
});

test('reference restoration dispatches only to the owning real Cordis Session and converts chip coordinates',async()=>{
 const {Context}=await import('@deepseek-ai/cordis');const root=new Context(),current=root.extend({session:'current'}),other=root.extend({session:'other'});
 current[Context.filter]=listener=>listener.session==='current';
 const encoded=JSON.stringify({session_id:'old',project_id:'p',type:'layer',id:'l',version:productionVersion}),prefix='@GIS(existing)',token='@GIS('+encoded+')';
 const events=[];other.on('slash/input-insert-reference',()=>{events.push('foreign');return true;});current.on('slash/input-insert-reference',value=>{events.push(value);return true;});
 let block;const ctx={sessions:{scope:()=>current},conversation:{blocks:{storeFor:()=>({getSnapshot:()=>block}),set:(_id,value)=>block=value}}};
 await restoreGisDraftReferences(ctx,'current',{draft:prefix+' '+token,draftRev:7,phase:'plain',occurrences:[{offset:0,length:prefix.length,source:'another',ref:'other'}]},signal(),async()=>({ok:true,json:async()=>({references:[ref]})}));
 assert.equal(events.length,1);assert.equal(events[0].span.start,2);assert.equal(events[0].span.end,2+token.length);assert.equal(block,undefined);
});
