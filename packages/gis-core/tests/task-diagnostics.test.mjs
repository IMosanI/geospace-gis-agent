import test from 'node:test';
import assert from 'node:assert/strict';
import {validateCall} from '../src/gateway.mjs';
import {compileComponent,domHarness,React,deferred,act} from './helpers/react-dom.mjs';
const Dialog=await compileComponent(new URL('../src/workbench/TaskDiagnostics.tsx',import.meta.url),'TaskDiagnostics');
test('diagnostics route has only project/task identifiers and refuses caller-selected paths',()=>{
 assert.equal(validateCall({path:'/v1/projects/p/tasks/t/diagnostics'}).method,'GET');
 assert.throws(()=>validateCall({path:'/v1/projects/p/tasks/t/diagnostics?path=secret'}));
 assert.throws(()=>validateCall({path:'/v1/projects/p/tasks/../diagnostics'}));
});
test('diagnostic viewer displays attempt logs and aborts a pending read when closed',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());let signal;
 globalThis.fetch=async(_url,options)=>{signal=options.signal;return {ok:true,json:async()=>({status:200,data:{attempts:[{attempt:2,log:'RuntimeError · redacted log'}]}})};};
 await v.render(React.createElement(Dialog,{projectId:'p',taskId:'t',onClose(){}}));assert.match(v.container.textContent,/第 2 次执行/);assert.match(v.container.textContent,/RuntimeError/);
 const pending=deferred();globalThis.fetch=async(_url,options)=>{signal=options.signal;return pending.promise;};
 await v.render(React.createElement(Dialog,{projectId:'p',taskId:'other',onClose(){}}));await v.render(null);assert.equal(signal.aborted,true);
 await act(async()=>pending.resolve({ok:true,json:async()=>({status:200,data:{attempts:[]}})}));
});
