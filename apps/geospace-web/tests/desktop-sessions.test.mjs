import test from 'node:test';
import assert from 'node:assert/strict';
import {createSessionMonitor, readDesktopSessions} from '../src/desktop-sessions.mjs';

test('only reads the chosen project; outer HTTP and inner gateway failures are not a disconnected status', async () => {
  const calls = [];
  const signal = new AbortController().signal;
  const sessions = [{host:'qgis',session_id:'test',host_version:'3.40',binding_state:'unbound',updated_at:'2026-12-25T05:00:00Z'}];
  const success = async (path, options) => {
    calls.push({path,options});
    return Response.json({status:200, data:{sessions}});
  };
  assert.deepEqual(await readDesktopSessions('project-1',signal,success), sessions);
  assert.equal(calls[0].path,'/api/geospace/request');
  assert.equal(calls[0].options.signal,signal);
  assert.deepEqual(JSON.parse(calls[0].options.body),{method:'GET',path:'/v1/projects/project-1/desktop-sessions'});
  await assert.rejects(readDesktopSessions('project-1',signal,async()=>Response.json({status:503,data:{sessions:[]}})));
  await assert.rejects(readDesktopSessions('project-1',signal,async()=>Response.json({status:200,data:[]}, {status:502})));
  await assert.rejects(readDesktopSessions('project-1',signal,async()=>Response.json({status:200,data:{value:[]}})));
  await assert.rejects(readDesktopSessions('project-1',signal,async()=>Response.json({status:200,data:{sessions:[{}]}})));
  await assert.rejects(readDesktopSessions('project-1',signal,async()=>Response.json({status:200,
    data:{sessions:[{...sessions[0],active_layer:{name:'设施',kind:'vector',fields:'wrong-schema'}}]}})));
  await assert.rejects(readDesktopSessions('../project-2',signal,success));
  assert.equal(calls.length,1);
});

function setup() {
  const pending=[], reports=[], timers=new Map();
  let visible=true, next=0;
  const driver = createSessionMonitor({
    read:signal=>new Promise((resolve,reject)=>pending.push({signal,resolve,reject})),
    notify:state=>reports.push(state), active:()=>visible,
    later:(fn,ms)=>{const id=++next;timers.set(id,{fn,ms});return id;}, clear:id=>timers.delete(id),delay:50,deadline:20
  });
  return {driver,pending,reports,timers,active(value){visible=value;driver.visibility();},
    fire(ms){for(const [id,v] of timers){if(v.ms===ms){timers.delete(id);v.fn();return true;}}return false;}};
}
const settled = () => new Promise(done=>setImmediate(done));
test('one read at a time, next read after completion; transport failure clears prior live rows', async () => {
  const f=setup();f.driver.visibility();f.driver.refresh();await settled();
  assert.equal(f.pending.length,1);assert.equal(f.fire(50),false);
  f.pending[0].resolve([{host:'qgis'}]);await settled();
  assert.equal(f.reports.at(-1).phase,'ready');
  assert.equal(f.fire(50),true);await settled();
  f.pending[1].reject(new Error('offline'));await settled();
  assert.deepEqual(f.reports.at(-1).sessions,[]);assert.equal(f.reports.at(-1).phase,'error');
  f.driver.dispose();assert.equal(f.timers.size,0);
});
test('losing focus suspends requests and clears previous host metadata; obsolete responses cannot restore it',async()=>{
  const f=setup();f.driver.visibility();await settled();f.active(false);
  assert.equal(f.pending[0].signal.aborted,true);
  assert.deepEqual(f.reports.at(-1),{phase:'paused', sessions:[], busy:false});
  f.driver.refresh();await settled();assert.equal(f.pending.length,1);
  f.active(true);await settled();
  f.pending[0].resolve([{host:'stale-host'}]);await settled();
  assert.notEqual(f.reports.at(-1).phase,'ready');
  f.pending[1].resolve([]);await settled();assert.deepEqual(f.reports.at(-1).sessions,[]);
  f.driver.dispose();assert.equal(f.timers.size,0);
});
test('project disposal cancels in-flight request, and timeout cannot be misreported as live',async()=>{
  const f=setup();f.driver.visibility();await settled();assert.equal(f.fire(20),true);
  assert.equal(f.pending[0].signal.aborted,true);f.pending[0].resolve([{host:'qgis'}]);await settled();
  assert.equal(f.reports.at(-1).phase,'error');assert.deepEqual(f.reports.at(-1).sessions,[]);
  f.driver.refresh();await settled();f.driver.dispose();
  const before=f.reports.length;
  assert.equal(f.pending[1].signal.aborted,true);f.pending[1].resolve([{host:'old-project'}]);await settled();
  assert.equal(f.reports.length,before);assert.equal(f.timers.size,0);
});
