import test from 'node:test';import assert from 'node:assert/strict';
import {runBrowserTask} from '../src/processing/task-runner.mjs';
const base={projectId:'p',taskId:'t'},job={engine_id:'browser-jsts',computation:{}};
function environment(){const calls=[],phases=[];let lost=false;const api=async(method,path,body)=>{calls.push({method,path,body});if(path.endsWith('/claim'))return {lease_token:'token'};if(path.endsWith('/input'))return job;if(path.endsWith('/result')){if(lost){lost=false;throw Error('lost response');}return {id:'t',status:'succeeded'};}if(path.endsWith('/heartbeat'))return {active:true,task:{status:'running'}};return {id:'t',status:'queued'};};return {calls,phases,api,onPhase:p=>phases.push(p),lose:()=>lost=true};}
test('one authorized browser task computes real input and publishes under the original lease',async()=>{
 const e=environment(),r=await runBrowserTask({...base,...e,compute:async(j,s)=>{assert.equal(j,job);assert.equal(s.aborted,false);return {geojson:{type:'FeatureCollection',features:[]}};}});
 assert.equal(r.id,'t');assert.deepEqual(e.phases,['claiming','loading','calculating','saving','succeeded']);assert.equal(e.calls.filter(c=>c.path.endsWith('/claim')).length,1);assert.equal(e.calls.at(-1).body.lease_token,'token');assert.equal(e.calls.some(c=>c.path.endsWith('/release')),false);
});
test('lost publication response retries identical bytes and token, without a second computation or task',async()=>{
 const e=environment();e.lose();let computes=0;await runBrowserTask({...base,...e,compute:async()=>{computes++;return {tiff_base64:'bytes',metadata:{unit:'mm'}};}});
 const publications=e.calls.filter(c=>c.path.endsWith('/result'));assert.equal(publications.length,2);assert.equal(publications[0].body,publications[1].body);assert.equal(computes,1);
});
test('closing the workbench aborts computation and requeues the same task; genuine kernel errors fail it',async()=>{
 const e=environment(),abort=new AbortController();await assert.rejects(runBrowserTask({...base,...e,signal:abort.signal,compute:async(_j,s)=>{abort.abort(new DOMException('closed','AbortError'));s.throwIfAborted();}}),{name:'AbortError'});assert.equal(e.calls.at(-1).body.outcome,'queued');assert.equal(e.calls.some(c=>c.path.endsWith('/result')),false);
 const x=environment();await assert.rejects(runBrowserTask({...base,...x,compute:async()=>{throw Error('bad geometry');}}),/bad geometry/);assert.equal(x.calls.at(-1).body.outcome,'failed');assert.equal(x.calls.at(-1).body.error,'bad geometry');
});
test('unclaimed or already-aborted tasks cannot release somebody else execution',async()=>{
 const e=environment(),abort=new AbortController();abort.abort();await assert.rejects(runBrowserTask({...base,...e,signal:abort.signal,compute:async()=>{}}),{name:'AbortError'});assert.equal(e.calls.length,0);
 await assert.rejects(runBrowserTask({...base,...e,api:async()=>{throw Error('busy');},compute:async()=>{}}),/busy/);assert.equal(e.calls.length,0);
});

test('an input above browser budget remains queued so the user can choose GIS service',async()=>{
 const e=environment(),api=async(method,path,body,signal,timeout)=>{if(path.endsWith('/input'))throw Object.assign(Error('pixel budget exceeded'),{status:413});return e.api(method,path,body,signal,timeout);};
 await assert.rejects(runBrowserTask({...base,...e,api,compute:async()=>{throw Error('must not compute');}}),/budget/);assert.equal(e.calls.at(-1).body.outcome,'queued');assert.equal(e.calls.at(-1).body.error,'pixel budget exceeded');
});
