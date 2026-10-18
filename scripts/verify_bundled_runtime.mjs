// Run with native Node on the target OS. Inputs must be synthetic file envelopes.
import {readFile,writeFile} from 'node:fs/promises';
import assert from 'node:assert/strict';
import {join,resolve,sep} from 'node:path';
import {execFileSync} from 'node:child_process';
import {createManagedRuntime} from '../plugins/dsh-geospace/src/managed-runtime.mjs';
const [runtimeRoot,dataDirectory,evidenceDirectory]=process.argv.slice(2);
const runtime=await createManagedRuntime({runtimeRoot,dataDirectory});
const call=async(path,body)=>{
  const response=await fetch(runtime.origin+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'content-type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(30000)});
  const value=await response.json();assert.ok(response.ok,JSON.stringify(value));return value;
};
const receipt={platform:process.platform+'-'+process.arch,system_python_used:false};
try{
  const manifest=JSON.parse(await readFile(join(runtimeRoot,'manifest.json'),'utf8'));
  const python=resolve(runtimeRoot,manifest.python);
  receipt.interpreter=JSON.parse(execFileSync(python,['-X','utf8','-B','-s','-c',
    'import importlib,json,site,sys; names=["_sqlite3","ssl","numpy","rasterio","pyogrio","pyproj","shapely","matplotlib","scipy","sklearn","psycopg"]; print(json.dumps({"executable":sys.executable,"prefix":sys.prefix,"user_site":site.ENABLE_USER_SITE,"utf8":sys.flags.utf8_mode,"modules":{n:importlib.import_module(n).__spec__.origin for n in names}}))'
  ],{encoding:'utf8',env:{...process.env,PYTHONHOME:'',PYTHONPATH:'',PYTHONNOUSERSITE:'1'}}));
  const pythonRoot=resolve(runtimeRoot,'python');
  for(const path of [receipt.interpreter.executable,receipt.interpreter.prefix,...Object.values(receipt.interpreter.modules)])assert.ok(['built-in','frozen'].includes(path)||resolve(path)===pythonRoot||resolve(path).startsWith(pythonRoot+sep),'Dependency outside runtime: '+path);
  assert.equal(receipt.interpreter.user_site,false);assert.equal(receipt.interpreter.utf8,1);
  const started=Date.now();await runtime.start();receipt.startup_ms=Date.now()-started;
  receipt.status=await call('/v1/system/status');
  const demo=await call('/v1/rasters/demo',{});assert.ok(demo.rasters.length>0);assert.equal(demo.datasets.length,1);receipt.demo_resources=true;
  const project=await call('/v1/projects',{name:'Bundled native verification'});receipt.project_id=project.id;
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
    const taskStarted=Date.now(),deadline=taskStarted+195000; // Service workers have a 180 s limit, including first-use font indexing.
    let task=await call('/v1/projects/'+project.id+'/tasks',{request_key:'native-'+name,tool_id,input,output_name:'Native '+name});
    while(Date.now()<deadline&&!['succeeded','failed'].includes(task.status)){
      await new Promise(resolve=>setTimeout(resolve,250));task=await call('/v1/projects/'+project.id+'/tasks/'+task.id);
    }
    assert.equal(task.status,'succeeded',JSON.stringify(task));receipt.tasks[name]={...task,verification_duration_ms:Date.now()-taskStarted};
  }
  const legacy=await call('/v1/project-packages/legacy',{request_key:'native-legacy',name:'Legacy CCB native',document:{version:1,view:{center:[474.17,22.32],zoom:10},layers:[{id:'old',name:'Old school',path:'C:/old/schools.geojson',kind:'vector',visible:true,fillColor:'#556677',circleColor:'#abcdef',circleRadius:7}]}});
  assert.equal(legacy.project.layers.length,1);assert.equal(legacy.project.layers[0].style.point_radius,7);
  assert.ok(Math.abs(legacy.project.view.center[0]-114.17)<0.000001);assert.equal(legacy.project.view.zoom,11);
  receipt.legacy={project_id:legacy.project.id,missing_resources:legacy.summary.missing_resources};
  receipt.python_environment=await call('/v1/projects/'+project.id+'/python/environment');
  assert.equal(receipt.python_environment.os_sandbox,false);
  for(const [name,output_kind,inputs,code] of [
    ['python-report','report',[],"import shapely, rasterio; result={'native':True}; print('Python GIS ready')"],
    ['python-vector','vector',[receipt.imports.shape.resource],"import json; from pathlib import Path; source=json.loads(Path(inputs[0]).read_text(encoding='utf-8')); Path(output_path).write_text(json.dumps(source),encoding='utf-8'); print('vector copied')"],
    ['python-raster','raster',[receipt.imports.raster.resource],"import shutil; shutil.copyfile(inputs[0],output_path); print('raster copied')"],
  ]){
    let task=await call('/v1/projects/'+project.id+'/tasks',{request_key:'native-'+name,tool_id:'python.run',input:{code,inputs,output_kind,timeout:120},output_name:name});
    await new Promise(resolve=>setTimeout(resolve,500));
    task=await call('/v1/projects/'+project.id+'/tasks/'+task.id);
    assert.equal(task.status,'queued');assert.equal(task.execution.confirmed,false);
    await call('/v1/projects/'+project.id+'/tasks/'+task.id+'/confirm-python',{review_hash:task.execution.review_hash});
    const deadline=Date.now()+130000;
    while(Date.now()<deadline&&!['succeeded','failed'].includes(task.status)){
      await new Promise(resolve=>setTimeout(resolve,250));task=await call('/v1/projects/'+project.id+'/tasks/'+task.id);
    }
    assert.equal(task.status,'succeeded',JSON.stringify(task));
    const artifact=await call('/v1/artifacts/'+task.artifact_id);
    assert.equal(artifact.metadata.python.exit_code,0);
    if(output_kind!=='report')assert.ok(task.output_layer_id);
    receipt.tasks[name]=task;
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
