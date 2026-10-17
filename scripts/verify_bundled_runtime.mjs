// Run with native Node on the target OS. Inputs must be synthetic file envelopes.
import {readFile,writeFile} from 'node:fs/promises';
import assert from 'node:assert/strict';
import {join} from 'node:path';
import {createManagedRuntime} from '../plugins/dsh-geospace/src/managed-runtime.mjs';
const [runtimeRoot,dataDirectory,evidenceDirectory]=process.argv.slice(2);
const runtime=await createManagedRuntime({runtimeRoot,dataDirectory});
const call=async(path,body)=>{
  const response=await fetch(runtime.origin+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'content-type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(30000)});
  const value=await response.json();assert.ok(response.ok,JSON.stringify(value));return value;
};
const receipt={platform:process.platform+'-'+process.arch,system_python_used:false};
try{
  const started=Date.now();await runtime.start();receipt.startup_ms=Date.now()-started;
  receipt.status=await call('/v1/system/status');
  const demo=await call('/v1/rasters/demo',{});assert.ok(demo.rasters.length>0);assert.equal(demo.datasets.length,1);receipt.demo_resources=true;
  const project=await call('/v1/projects',{name:'F2 bundled native verification'});receipt.project_id=project.id;
  const inputs=JSON.parse(await readFile(join(evidenceDirectory,'inputs.json'),'utf8'));
  receipt.imports={};
  for(const [name,input] of Object.entries(inputs)){
    const result=await call('/v1/files/import',input);receipt.imports[name]=result;
    await call('/v1/projects/'+project.id+'/layers',{name,resource:result.resource});
  }
  const source={kind:'dataset',id:receipt.imports.shape.resource.id};
  receipt.tasks={};
  for(const [name,tool_id,input] of [
    ['buffer','vector.buffer',{source,distance:100,unit:'m'}],
    ['raster','raster.stats',{source:{kind:'raster',id:receipt.imports.raster.resource.id},band:1}],
    ['map','map.thematic',{source,field:'pupils',scheme:'equal',classes:2,preset:'thumbnail',fmt:'png',title:'Bundled native GIS'}],
  ]){
    let task=await call('/v1/projects/'+project.id+'/tasks',{request_key:'native-'+name,tool_id,input,output_name:'Native '+name});
    for(let count=0;count<300&&!['succeeded','failed'].includes(task.status);count++){
      await new Promise(resolve=>setTimeout(resolve,100));task=await call('/v1/projects/'+project.id+'/tasks/'+task.id);
    }
    assert.equal(task.status,'succeeded',JSON.stringify(task));receipt.tasks[name]=task;
  }
  const before=await call('/v1/projects/'+project.id);
  await runtime.stop();assert.equal(runtime.info().state,'stopped');
  await runtime.start();receipt.recovered=await call('/v1/projects/'+project.id);
  assert.ok(before.layers.length>=3);
  assert.deepEqual(receipt.recovered.layers.map(layer=>layer.id),before.layers.map(layer=>layer.id));receipt.restart_preserved=true;
  await runtime.stop();receipt.stopped=true;
  await writeFile(join(evidenceDirectory,'native-runtime.json'),JSON.stringify(receipt,null,2));
  console.log(JSON.stringify({platform:receipt.platform,startup_ms:receipt.startup_ms,task_status:Object.fromEntries(Object.entries(receipt.tasks).map(([name,task])=>[name,task.status])),restart_preserved:receipt.restart_preserved,stopped:true}));
}catch(error){
  // This harness uses only synthetic input and a dedicated test data directory.
  console.error((await readFile(runtime.info().log_path,'utf8').catch(()=>'' )).slice(-8000));throw error;
}finally{await runtime.stop();}
