import test from 'node:test';
import assert from 'node:assert/strict';
import {openProjectSession,sessionWorkspaceMatches,gisSessionKey} from '../src/projectSession.mjs';
import {deferred} from './helpers/react-dom.mjs';
function fixture(){
 const calls=[],data=new Map([[gisSessionKey('p'),'saved']]),abort=new AbortController();
 const ref={binding:{session:{}},ready:Promise.resolve(),release:()=>calls.push('release')};
 const ctx={sessions:{refresh:async()=>calls.push('refresh'),list:{getSnapshot:()=>({ids:['saved'],byId:{saved:{cwd:'/gis/p',origin:'root'}}})},create:async({cwd})=>{calls.push(['create',cwd]);return 'created';},retain:(id,options)=>{calls.push(['retain',id,options.source]);return ref;}},uiConversation:{binding:()=>({activate:view=>calls.push(['activate',view])})},uiWorkspace:{openSession:()=>calls.push('navigate')}};
 const fetcher=async(_url,options)=>{const body=JSON.parse(options.body);calls.push(['context',body]);return {ok:true,json:async()=>({cwd:'/gis/'+body.project_id,project_id:body.project_id})};};
 const storage={getItem:key=>data.get(key),setItem:(key,value)=>data.set(key,value)};
 return {ctx,calls,data,abort,ref,args:{projectId:'p',signal:abort.signal,storage,fetcher}};
}
test('workbench retains its project session, binds before Chat activation, and never navigates or cancels a turn',async()=>{
 const f=fixture();const result=await openProjectSession(f.ctx,f.args);assert.equal(result.reference,f.ref);assert.equal(result.id,'saved');
 assert.deepEqual(f.calls.filter(c=>Array.isArray(c)),[['context',{project_id:'p'}],['retain','saved','geospaceWorkbench'],['context',{project_id:'p',session_id:'saved'}],['activate','chat']]);
 assert.equal(f.calls.includes('release'),false);assert.equal(f.calls.includes('navigate'),false);result.reference.release();assert.equal(f.calls.filter(c=>c==='release').length,1);
});
test('deleted, archived, subagent or differently owned sessions create a new session without mutating the original',async()=>{
 for(const summary of [null,{cwd:'/elsewhere',origin:'root'},{cwd:'/gis/p',origin:'subagent'},{cwd:'/gis/p',archived:true}]){
  const f=fixture();f.ctx.sessions.list.getSnapshot=()=>({ids:summary?['saved']:[],byId:summary?{saved:summary}:{}});
  const result=await openProjectSession(f.ctx,f.args);assert.equal(result.id,'created');assert.equal(f.data.get(gisSessionKey('p')),'created');assert.deepEqual(f.calls.find(c=>c?.[0]==='create'),['create','/gis/p']);
 }
});
test('workspace comparison honors Windows path separators and casing without weakening Linux identity',()=>{
 const slash=String.fromCharCode(92);assert.ok(sessionWorkspaceMatches('C:'+slash+'GIS'+slash+'P','c:/gis/p/'));
 assert.ok(sessionWorkspaceMatches(slash+slash+'wsl.localhost'+slash+'Ubuntu'+slash+'home'+slash+'p','//wsl.localhost/ubuntu/home/p'));
 assert.equal(sessionWorkspaceMatches('/GIS/p','/gis/p'),false);assert.equal(sessionWorkspaceMatches('/gis/p-other','/gis/p'),false);assert.equal(sessionWorkspaceMatches(undefined,'/gis/p'),false);
});
test('failed history or binding releases exactly the retained reference, and never activates unbound Chat',async()=>{
 for(const phase of ['history','binding']){
  const f=fixture();if(phase==='history')f.ref.ready=Promise.reject(new Error('history unavailable'));
  else f.args.fetcher=async(_url,options)=>JSON.parse(options.body).session_id?{ok:false,json:async()=>({error:'context unavailable'})}:{ok:true,json:async()=>({cwd:'/gis/p'})};
  await assert.rejects(openProjectSession(f.ctx,f.args),/unavailable/);assert.equal(f.calls.filter(c=>c==='release').length,1);assert.ok(!f.calls.some(c=>c?.[0]==='activate'));
 }
});
test('aborted opening cannot attach a late reference or create after cancellation',async()=>{
 const f=fixture(),pending=deferred();f.ref.ready=pending.promise;
 const opened=openProjectSession(f.ctx,f.args);await new Promise(resolve=>setImmediate(resolve));f.abort.abort();pending.resolve();await assert.rejects(opened);assert.equal(f.calls.filter(c=>c==='release').length,1);assert.ok(!f.calls.some(c=>c?.[0]==='activate'));
 const early=fixture();early.abort.abort();await assert.rejects(openProjectSession(early.ctx,early.args));assert.deepEqual(early.calls,[]);
});
test('a superseded create and rapid reopening share one host session and keep the original project identity',async()=>{
 const f=fixture(),pending=deferred();f.data.clear();f.ctx.sessions.create=async()=>{f.calls.push('create');return pending.promise;};
 const first=openProjectSession(f.ctx,f.args),rejected=assert.rejects(first);await new Promise(resolve=>setImmediate(resolve));f.abort.abort();
 const second=openProjectSession(f.ctx,{...f.args,signal:new AbortController().signal});await new Promise(resolve=>setImmediate(resolve));pending.resolve('same');await rejected;const result=await second;
 assert.equal(result.id,'same');assert.equal(f.calls.filter(c=>c==='create').length,1);assert.equal(f.data.get(gisSessionKey('p')),'same');
});
