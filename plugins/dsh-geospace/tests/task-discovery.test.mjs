import test from 'node:test';
import assert from 'node:assert/strict';
import {registerAssistant} from '../src/assistant-host.mjs';
test('historical task discovery finds names in the project and sends only bounded metadata',async()=>{
 const tools=[],calls=[],tasks=Array.from({length:25},(_,i)=>({id:'t'+i,status:'succeeded',artifact_id:'a'+i,output_layer_id:null,request:{tool_id:'map.thematic',output_name:'学校规模地图',input:{code:'must not be returned'}}}));
 const api={data:async call=>{calls.push(call);return {tasks};}};
 registerAssistant({on(){},tools:{register:t=>tools.push(t)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}}},{},api);
 const tool=tools.find(t=>t.name==='gis_task'),options={signal:new AbortController().signal};
 const result=await tool.execute({project_id:'p',action:'list',search:'学校 规模'},options);
 assert.equal(calls[0].path,'/v1/projects/p/tasks');assert.equal(result.tasks.length,20);assert.equal(result.matching_count,25);assert.equal(result.truncated,true);assert.equal(result.tasks[0].request,undefined);
 assert.equal((await tool.execute({project_id:'p',action:'list',search:'不存在'},options)).tasks.length,0);
 await assert.rejects(()=>tool.execute({project_id:'p',action:'wait'},options),/task_id is required/);
});
