import test from 'node:test';
import assert from 'node:assert/strict';
import {probeService, PLUGIN_VERSION} from '../src/service-status.mjs';
import {validateCall} from '../src/gateway.mjs';
import {serviceStatus,connectService} from '../src/workbench/serviceConnection.mjs';
import {withDeadline} from '../src/workbench/requestDeadline.mjs';
const good = {service:'geospace-gis',service_version:'0.6.0',protocol_version:1,features:['projects','persistent_tasks','model_builder','tool_search','system_status','project_sources','project_references'],ready:true,checks:{qgis:{status:'optional_missing'}}};
const api = (reply) => ({origin:'http://127.0.0.1:18768',reply});

test('diagnostics reports versions and optional engines without blocking usable core',async()=>{
 const result=await probeService(api(async()=>({status:200,data:good})));
 assert.equal(result.state,'ready');assert.equal(result.plugin_version,PLUGIN_VERSION);assert.equal(result.backend_origin,'http://127.0.0.1:18768');
 assert.equal((await probeService(api(async()=>({status:200,data:{...good,ready:false}})))).state,'degraded');
 assert.equal(validateCall({path:'/v1/system/status'}).method,'GET');
 assert.throws(()=>validateCall({method:'POST',path:'/v1/system/stop',body:{}}));
});

test('diagnostics rejects legacy endpoints, wrong programs and incompatible protocols',async()=>{
 assert.equal((await probeService(api(async()=>({status:404,data:{}})))).code,'status_not_supported');
 const wrong=await probeService(api(async()=>({status:200,data:{service:'unrelated',secret:'do-not-echo'}})));
 assert.equal(wrong.code,'wrong_service');assert.ok(!JSON.stringify(wrong).includes('do-not-echo'));
 for(const service of [{...good,protocol_version:2},{...good,protocol_version:true},{...good,features:['projects']}])assert.equal((await probeService(api(async()=>({status:200,data:service})))).code,'incompatible_protocol');
 assert.equal((await probeService(api(async()=>({status:503,data:{detail:'private local path'}})))).code,'backend_error');
});

test('never-responding transport is bounded and aborted; network errors are sanitized',async()=>{
 let signal;
 const result=await probeService(api((_input,s)=>{signal=s;return new Promise(()=>{});}),undefined,{timeoutMs:15});
 assert.equal(result.code,'timeout');assert.equal(signal.aborted,true);
 const error=new TypeError('secret URL');error.cause={code:'ECONNREFUSED'};
 const failed=await probeService(api(async()=>{throw error;}));assert.equal(failed.code,'connection_refused');assert.ok(!JSON.stringify(failed).includes('secret URL'));
});

test('caller cancellation propagates immediately even when a transport ignores its signal',async()=>{
 const control=new AbortController();let child;
 const promise=probeService(api((_input,s)=>{child=s;return new Promise(()=>{});}),control.signal);
 const reason=new Error('caller stopped');control.abort(reason);
 await assert.rejects(promise,error=>error===reason);assert.equal(child.aborted,true);
});

test('client distinguishes expired login and stale plugin instead of waiting indefinitely',async t=>{
 const original=globalThis.fetch;t.after(()=>{globalThis.fetch=original;});
 for(const [status,message] of [[401,'登录'],[403,'登录'],[404,'托盘']]){
  globalThis.fetch=async()=>({status,ok:false});await assert.rejects(()=>serviceStatus(),new RegExp(message));
 }
 globalThis.fetch=async()=>({status:200,ok:true,json:async()=>({state:'unexpected'})});await assert.rejects(()=>serviceStatus(),/版本/);
 let signal;globalThis.fetch=(_url,options)=>{signal=options.signal;return new Promise(()=>{});};
 await assert.rejects(()=>serviceStatus(undefined,15),error=>error.name==='TimeoutError');assert.equal(signal.aborted,true);
});

test('client deadline covers a stalled JSON body and cleans parent cancellation',async()=>{
 await assert.rejects(()=>withDeadline(()=>new Promise(()=>{}),undefined,15),error=>error.name==='TimeoutError');
 const parent=new AbortController(),promise=withDeadline(()=>new Promise(()=>{}),parent.signal,1000);parent.abort(new Error('closed'));
 await assert.rejects(promise,/closed/);
});

test('bundled startup waits for readiness, supports explicit retry, and stays cancellable',async t=>{
 const old=globalThis.fetch;t.after(()=>{globalThis.fetch=old;});let reads=0,starts=0;
 globalThis.fetch=async(url)=>url.endsWith('/start')?(starts++,new Response('{}')):Response.json({state:++reads<3?'starting':'ready'});
 const states=[];assert.equal((await connectService(undefined,{restart:true,pollMs:1,onStatus:s=>states.push(s.state)})).state,'ready');
 assert.deepEqual(states,['starting','starting','ready']);assert.equal(starts,1);
 globalThis.fetch=async()=>Response.json({state:'starting'});
 await assert.rejects(connectService(undefined,{pollMs:1,timeoutMs:15}),error=>error.name==='TimeoutError');
});
