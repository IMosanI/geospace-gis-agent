import test from 'node:test';
import assert from 'node:assert/strict';
import {validateCall} from '../src/gateway.mjs';
import {apply} from './helpers/host.mjs';
import {pythonModelScript} from '../src/workbench/modelBuilder/pythonExport.mjs';
import {spawnSync} from 'node:child_process';
test('model gateway exposes only the explicit project model surface',()=>{
 for(const path of ['/v1/model-tools','/v1/projects/p/models','/v1/projects/p/models/m','/v1/projects/p/model-runs','/v1/projects/p/model-runs/r'])assert.doesNotThrow(()=>validateCall({path}));
 for(const path of ['/v1/projects/p/models','/v1/projects/p/models/validate','/v1/projects/p/model-runs','/v1/projects/p/model-runs/r/cancel','/v1/projects/p/model-runs/r/verify'])assert.doesNotThrow(()=>validateCall({method:'POST',path,body:{}}));
 assert.doesNotThrow(()=>validateCall({method:'PATCH',path:'/v1/projects/p/models/m',body:{}}));
 assert.doesNotThrow(()=>validateCall({method:'DELETE',path:'/v1/projects/p/models/m?revision=1'}));
 for(const call of [{path:'/v1/projects/p/model-runs/r/verify'},{method:'DELETE',path:'/v1/projects/p/models/m'},{method:'POST',path:'/v1/projects/p/models/m/run',body:{}},{path:'/v1/projects/p/model-runs/r?token=secret'},{method:'PATCH',path:'/v1/projects/p/model-runs/r',body:{}}])assert.throws(()=>validateCall(call));
});
test('GIS agent author saves validated review drafts without running a model',async t=>{
 const tools=[],ctx={on(){},tools:{register:t=>tools.push(t)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}},sessionController:{}};
 apply(ctx,{backendUrl:'http://127.0.0.1:8768'});
 const tool=tools.find(t=>t.name==='gis_model');assert.ok(tool);
 const original=globalThis.fetch;t.after(()=>{globalThis.fetch=original;});const calls=[];
 globalThis.fetch=async(url,request)=>{calls.push({url,method:request.method,body:JSON.parse(request.body)});return {status:200,headers:new Headers({'content-type':'application/json'}),json:async()=>url.endsWith('/validate')?{valid:true,issues:[]}:{id:'m',revision:1,graph:{version:1,name:'Draft',nodes:[],edges:[]}}};};
 const result=await tool.execute({project_id:'p',action:'save',graph:{version:1,name:'Draft',nodes:[],edges:[]}},{signal:new AbortController().signal});
 assert.equal(result.review_required,true);assert.equal(calls.length,2);assert.ok(calls[0].url.endsWith('/validate'));assert.ok(calls.every(c=>!c.url.includes('model-runs')));
 await assert.rejects(()=>tool.execute({project_id:'p',action:'save',model_id:'m',graph:{}},{signal:new AbortController().signal}),/revision/);
 await assert.rejects(()=>tool.execute({project_id:'p',action:'run',graph:{}},{signal:new AbortController().signal}),/action.*must be one of/);
 assert.equal(calls.length,2);
});
test('Python export compiles model names as data and includes no credentials',()=>{
 const graph={version:1,name:'Dangerous " name\n import os; raise RuntimeError()',nodes:[],edges:[]};
 const source=pythonModelScript(graph,'p');
 const result=spawnSync('python3',['-c','import sys; compile(sys.stdin.read(), "model.py", "exec")'],{input:source,encoding:'utf8'});
 assert.equal(result.status,0,result.stderr);assert.ok(source.includes('/models/validate'));assert.ok(source.includes('ProxyHandler({})'));assert.ok(!source.includes('apikey_'));
});

test('exported Python checks bindings before saving, then submits the latest reviewed version',()=>{
 const graph={version:1,name:'Water',nodes:[{id:'image',kind:'input',layer_id:'scene'}],edges:[]};
 const before={kind:'raster',id:'old',version:'first'},after={kind:'raster',id:'new',version:'second'};
 const digest='b'.repeat(64);
 const invoke=(input,confirmation='')=>{
   const source=pythonModelScript(graph,'p',{image:input});
   const driver=`
import io, json, sys, urllib.request
current = json.loads(sys.argv[1])
review = {"expected_input_digest": sys.argv[2], "expected_inputs": {"image": current}}
class Service:
    def open(self, request, timeout):
        path = request.full_url.rsplit("/", 1)[1]
        print(path, file=sys.stderr)
        if path == "validate":
            data = {"valid": True, "warnings": [], "input_review": review, "resolved_inputs": {"image": current}}
        elif path == "models":
            data = {"id": "model", "revision": 1}
        else:
            body = json.loads(request.data)
            assert path == "model-runs" and all(body[k] == v for k, v in review.items())
            data = {"id": "run", "status": "succeeded"}
        return io.BytesIO(json.dumps(data).encode())
urllib.request.build_opener = lambda *_: Service()
exec(compile(sys.stdin.read(), "model.py", "exec"))
`;
   return spawnSync('python3',['-c',driver,JSON.stringify(after),digest],
     {input:source,encoding:'utf8',env:{...process.env,GEOSPACE_CONFIRM_REVIEW:confirmation}});
 };
 for(const confirmation of ['', 'a'.repeat(64)]){
   const held=invoke(before,confirmation);
   assert.notEqual(held.status,0);
   assert.match(held.stdout,/输入已变化.*first.*second/s);
   assert.ok(held.stderr.includes('GEOSPACE_CONFIRM_REVIEW='+digest));
   assert.doesNotMatch(held.stderr,/^models$|^model-runs$/m);
 }
 for(const result of [invoke(after),invoke(before,digest)]){
   assert.equal(result.status,0,result.stderr);
   assert.equal(JSON.parse(result.stdout).status,'succeeded');
 }
});

test('invalid AI model never writes or overwrites a saved draft',async t=>{
 const tools=[],ctx={on(){},tools:{register:tool=>tools.push(tool)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}},sessionController:{}};
 apply(ctx,{backendUrl:'http://127.0.0.1:8768'});
 const original=globalThis.fetch;t.after(()=>{globalThis.fetch=original;});const calls=[];
 globalThis.fetch=async(url,request)=>{calls.push(url);assert.ok(url.endsWith('/validate'));return {status:200,headers:new Headers({'content-type':'application/json'}),json:async()=>({valid:false,issues:[{message:'Missing input layer'}]})};};
 const tool=tools.find(t=>t.name==='gis_model');
 for(const update of [{},{model_id:'existing',revision:2}]){
  const result=await tool.execute({project_id:'p',action:'save',graph:{version:1,name:'Invalid',nodes:[],edges:[]},...update},{signal:new AbortController().signal});
  assert.equal(result.saved,false);assert.equal(result.validation.valid,false);assert.equal(result.model,undefined);
 }
 assert.equal(calls.length,2);
});

test('AI model catalog explains node discriminator and required final output port',async t=>{
 const tools=[],ctx={on(){},tools:{register:tool=>tools.push(tool)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}},sessionController:{}};
 apply(ctx,{backendUrl:'http://127.0.0.1:8768'});const old=globalThis.fetch;t.after(()=>{globalThis.fetch=old;});
 globalThis.fetch=async()=>({status:200,headers:new Headers({'content-type':'application/json'}),json:async()=>({tools:[{id:'vector.buffer'}]})});
 const catalog=await tools.find(tool=>tool.name==='gis_model').execute({project_id:'p',action:'catalog'},{signal:new AbortController().signal});
 assert.equal(catalog.tools[0].id,'vector.buffer');assert.equal(catalog.graph_format.node_discriminator,'kind');assert.ok(catalog.graph_format.edges.required.includes('target_port'));assert.ok(catalog.graph_format.edges.target_port.includes('target_port=source'));
});
