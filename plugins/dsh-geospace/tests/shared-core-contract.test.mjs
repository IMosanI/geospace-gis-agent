import test from 'node:test';
import assert from 'node:assert/strict';
import {registerAssistant} from '../src/assistant-host.mjs';
import {registerCore,clientFor} from '@geospace/gis-core/server';

test('DSH tool constructor adapts the complete shared tool and route surface',async()=>{
 const tools=[],routes=[],contexts=[];
 const ctx={on(){},tools:{register:tool=>tools.push(tool)},connection:{fetch:{register:route=>routes.push(route)}},systemPrompt:{context:value=>contexts.push(value),section(){}},sessionController:{}};
 const api=clientFor('http://127.0.0.1:8768');
 registerCore(ctx,api);registerAssistant(ctx,{},api);
 assert.deepEqual(tools.map(tool=>tool.name),['gis_status','gis_projects','gis_context','gis_vector','gis_source','gis_tools','gis_arcpy_status','gis_qgis_tools','gis_model','gis_run','gis_task','gis_import_geojson','gis_result']);
 assert.deepEqual(routes.map(route=>route.path),['/api/geospace/project-package','/api/geospace/wms','/api/geospace/engine','/api/geospace/status','/api/geospace/request','/api/geospace/download','/api/geospace/references','/api/geospace/context']);
 assert.equal(contexts.find(context=>context.name==='geospace:analysis-skill').text({scope:{}}),'');
 await assert.rejects(()=>tools.find(tool=>tool.name==='gis_run').execute({project_id:'p',tool_id:'vector.buffer',invented:true},{signal:new AbortController().signal}),/invalid arguments/);
});
