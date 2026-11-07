import test from 'node:test';
import assert from 'node:assert/strict';
import {apply} from './helpers/host.mjs';
import {validateCall} from '../src/gateway.mjs';
import {compileComponent, domHarness, React, act, deferred} from './helpers/react-dom.mjs';
const ToolboxWindow = await compileComponent(new URL('../src/workbench/ToolboxWindow.tsx',import.meta.url),'ToolboxWindow');
const extension = {id:'extension.zonal',name:'Zonal statistics',description:'Stats',input_schema:{},localizations:{'zh-CN':{name:'分区统计',description:'真实模块说明',aliases:['分区汇总']}}};

test('compiled DSH search delegates Chinese text to the common catalog and forwards cancellation',async t=>{
 const tools=[];apply({on(){},tools:{register:tool=>tools.push(tool)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}},sessionController:{}},{backendUrl:'http://127.0.0.1:8768'});
 const original=globalThis.fetch;t.after(()=>{globalThis.fetch=original;});const calls=[];
 globalThis.fetch=async(url,request)=>{calls.push({url,...request});return {status:200,headers:new Headers({'content-type':'application/json'}),json:async()=>url.endsWith('/search')?{tools:[extension],matching_count:1}:url.endsWith('/implementations')?{implementations:[]}:{tools:[extension]}};};
 const tool=tools.find(tool=>tool.name==='gis_tools'),signal=new AbortController().signal;
 const result=await tool.execute({search:'请做分区汇总'},{signal});
 assert.equal(result.tools[0].id,'extension.zonal');assert.equal(calls.length,1);
 assert.equal(calls[0].url,'http://127.0.0.1:8768/v1/tools/search');
 assert.deepEqual(JSON.parse(calls[0].body),{query:'请做分区汇总',limit:30});assert.equal(calls[0].signal,signal);
 const exact=await tool.execute({tool_id:'extension.zonal'},{signal});assert.deepEqual(exact.input_schema,{});
});

test('gateway exposes only the bounded search method without arbitrary catalog operations',()=>{
 assert.equal(validateCall({method:'POST',path:'/v1/tools/search',body:{query:'坡度'}}).method,'POST');
 for(const call of [{path:'/v1/tools/search'},{method:'POST',path:'/v1/tools/register',body:{}},{method:'POST',path:'/v1/tools/search?token=secret',body:{}}])assert.throws(()=>validateCall(call));
});

test('toolbox uses extension metadata and the common service, preserving full execution schemas',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const calls=[],run=[];
 globalThis.fetch=async(_url,request)=>{calls.push(JSON.parse(request.body));return {ok:true,json:async()=>({status:200,data:{tools:[{id:extension.id}],matching_count:1}})};};
 await v.render(React.createElement(ToolboxWindow,{tools:[extension],search:'分区汇总',onSearch(){},onRun:tool=>run.push(tool),onClose(){}}));
 await act(async()=>new Promise(resolve=>setTimeout(resolve,220)));
 assert.equal(calls[0].path,'/v1/tools/search');assert.equal(calls[0].body.query,'分区汇总');
 const button=[...v.container.querySelectorAll('button')].find(b=>b.textContent.includes('分区统计'));
 await v.click(button);
 assert.equal(run[0].id,extension.id);assert.equal(run[0].input_schema,extension.input_schema);
 assert.deepEqual(run[0].localizations,extension.localizations);
 assert.deepEqual(run[0].catalog.path,['扩展工具','其他工具']);
 assert.ok(v.container.textContent.includes('真实模块说明'));
});

test('toolbox cleans cancelled search and explicitly retains local metadata search when service fails',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const requests=[];
 globalThis.fetch=async(_url,request)=>{requests.push(request);throw new Error('offline');};
 await v.render(React.createElement(ToolboxWindow,{tools:[extension],search:'分区汇总',onSearch(){},onRun(){},onClose(){}}));
 await act(async()=>new Promise(resolve=>setTimeout(resolve,220)));
 assert.ok(v.container.textContent.includes('服务检索暂不可用'));assert.ok(v.container.textContent.includes('分区统计'));
 await v.render(null);assert.equal(requests[0].signal.aborted,true);
});


test('late result from a replaced query cannot overwrite the current tool matches',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const pending=deferred();
 const next={...extension,id:'extension.next',localizations:{'zh-CN':{name:'下一工具',description:'Next',aliases:['下一工具']}}};
 globalThis.fetch=async(_url,request)=>{const query=JSON.parse(request.body).body.query;return query==='旧查询'?pending.promise:{ok:true,json:async()=>({status:200,data:{tools:[{id:next.id}]}})};};
 const props={tools:[extension,next],onSearch(){},onRun(){},onClose(){}};
 await v.render(React.createElement(ToolboxWindow,{...props,search:'旧查询'}));
 await act(async()=>new Promise(resolve=>setTimeout(resolve,220)));
 await v.render(React.createElement(ToolboxWindow,{...props,search:'新查询'}));
 await act(async()=>new Promise(resolve=>setTimeout(resolve,220)));
 assert.ok(v.container.textContent.includes('下一工具'));
 await act(async()=>pending.resolve({ok:true,json:async()=>({status:200,data:{tools:[{id:extension.id}]}})}));
 assert.ok(v.container.textContent.includes('下一工具'));assert.ok(!v.container.textContent.includes('真实模块说明'));
});
