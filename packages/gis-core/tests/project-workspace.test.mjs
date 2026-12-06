import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act,deferred} from './helpers/react-dom.mjs';
const useWorkspace=await compileComponent(new URL('../src/workbench/useProjectWorkspace.ts',import.meta.url),'useProjectWorkspace');
const useWindows=await compileComponent(new URL('../src/workbench/useWorkbenchWindows.ts',import.meta.url),'useWorkbenchWindows');
test('switching projects aborts old requests and ignores a late server that disregards cancellation',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let state,oldSignal;const late=deferred(),errors=[],calls=[];
 globalThis.fetch=async(_url,options)=>{
  const path=JSON.parse(options.body).path;calls.push(path);
  if(path==='/v1/projects/a'){oldSignal=options.signal;await late.promise;}
  const id=path.split('/')[3],data=path.endsWith('/tasks')?{tasks:[]}:path.endsWith('/resource-status')?{layers:[]}:{id,revision:1,layers:[]};
  return {ok:true,json:async()=>({status:200,data})};
 };
 function Harness(){state=useWorkspace(error=>errors.push(error));return React.createElement('div',null,state.project?.id);}
 await v.render(React.createElement(Harness));let old;
 await act(async()=>{state.beginProject('a');old=state.refresh('a');});
 await act(async()=>{state.beginProject('b');await state.refresh('b');});
 assert.equal(oldSignal.aborted,true);assert.equal(state.project.id,'b');
 await act(async()=>{late.resolve();await old;});assert.equal(state.project.id,'b');assert.equal(calls.includes('/v1/projects/a/resource-status'),false);assert.deepEqual(errors,[]);
});
test('refreshes coalesce and unmount aborts a request without presenting a false failure',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let state,signal,calls=0;const pending=deferred(),errors=[];
 globalThis.fetch=async(_url,options)=>{calls++;signal=options.signal;await pending.promise;return {ok:true,json:async()=>({status:200,data:{id:'a',revision:1,layers:[]}})};};
 function Harness(){state=useWorkspace(error=>errors.push(error));return null;}
 await v.render(React.createElement(Harness));let one,two;
 await act(async()=>{state.beginProject('a');one=state.refresh('a');two=state.refresh('a');});assert.equal(calls,1);
 await v.render(null);assert.equal(signal.aborted,true);pending.resolve();await Promise.all([one,two]);assert.deepEqual(errors,[]);
});
test('project window reset closes editors and removes project references while retaining global preferences',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let state;
 function Harness(){state=useWindows();return null;}
 await v.render(React.createElement(Harness));
 await act(async()=>{state.setGeoserverOpen(true);state.setPythonTaskId('old-task');state.setRebindTarget({id:'old-layer'});state.setAuthorizedBrowserRuns(new Set(['old-run']));state.setPreferred({buffer:'qgis'});state.setSearch('buffer');});
 await act(async()=>state.resetWindows());
 assert.equal(state.geoserverOpen,false);assert.equal(state.pythonTaskId,undefined);assert.equal(state.rebindTarget,null);assert.equal(state.authorizedBrowserRuns.size,0);assert.deepEqual(state.preferred,{buffer:'qgis'});assert.equal(state.search,'buffer');
});

test('fresh project replies still propagate real style, visibility, order and resource changes',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let state;
 function Harness(){state=useWorkspace(()=>{});return null;}
 await v.render(React.createElement(Harness));
 const layers=['a','b'].map(id=>({id,visible:true,style:{opacity:1},resource:{id,version:'v1'}}));
 let next={id:'p',revision:1,layers};
 await act(async()=>state.setProject(next));
 for(const change of [
   list=>{list[0].style.opacity=.5;},list=>{list[0].visible=false;},
   list=>list.reverse(),list=>{list[0].resource.version='v2';},
 ]){
   const before=state.project.layers;
   next=structuredClone(next);next.revision++;change(next.layers);
   await act(async()=>state.setProject(next));
   assert.notEqual(state.project.layers,before);
   assert.deepEqual(state.project.layers,next.layers);
 }
});
