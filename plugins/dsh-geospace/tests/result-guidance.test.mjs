import test from 'node:test';
import assert from 'node:assert/strict';
import {registerAssistant} from '../src/assistant-host.mjs';
for(const [label,artifact,empty] of [['spatial',{type:'FeatureCollection',features:[{type:'Feature',properties:{},geometry:{type:'Point',coordinates:[114,22]}}]},false],['empty',{type:'FeatureCollection',features:[]},true],['report',{type:'PythonReport',result:{count:1}},null]]){
 test('result guidance distinguishes '+label+' from visual confirmation',async()=>{
  const tools=[],api={data:async({path})=>path.endsWith('/tasks/t')?{id:'t',artifact_id:'a',output_layer_id:empty===null?null:'l'}:artifact};
  registerAssistant({on(){},tools:{register:t=>tools.push(t)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}}},{},api);
  const result=await tools.find(t=>t.name==='gis_result').execute({project_id:'p',task_id:'t'},{signal:new AbortController().signal});
  assert.equal(result.artifact.features,undefined);
  if(empty===null)assert.equal(result.presentation,undefined);else{assert.deepEqual(result.output_resource,{kind:'artifact',id:'a'});assert.equal(result.presentation.empty_vector,empty);assert.equal(result.presentation.visual_verification,'not_performed_by_tool');assert.equal(result.presentation.action,empty?'查看空结果说明':'查看结果');}
 });
}

test('map result saves its registered bytes to project workspace without exposing a URL to guess',async t=>{
 const {mkdtemp,readFile,rm}=await import('node:fs/promises'),{tmpdir}=await import('node:os'),{join}=await import('node:path');
 const root=await mkdtemp(join(tmpdir(),'gis-map-export-'));t.after(()=>rm(root,{recursive:true,force:true}));const tools=[],bytes=Buffer.from('verified map fixture'),calls=[];
 const api={data:async({path})=>path.endsWith('/tasks/t')?{id:'t',status:'succeeded',artifact_id:'a'}:{type:'MapLayout',format:'png',download_url:'https://unrelated.invalid/map.png'},reply:async call=>{calls.push(call.path);return {status:200,encoding:'base64',data:bytes.toString('base64'),media_type:'image/png'};}};
 registerAssistant({on(){},tools:{register:t=>tools.push(t)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}}},{workspaceRoot:root},api);
 const output=await tools.find(t=>t.name==='gis_result').execute({project_id:'p',task_id:'t',save_map:true},{signal:new AbortController().signal});
 assert.deepEqual(calls,['/v1/artifacts/a/assets/map.png']);assert.equal(output.exported_map.file_path,join(root,'p','gis-results','t.png'));assert.deepEqual(await readFile(output.exported_map.file_path),bytes);assert.equal(output.exported_map.bytes,bytes.length);
});
