import test from 'node:test';
import assert from 'node:assert/strict';
import { apply } from './helpers/host.mjs';

test('published DSH compiler accepts all registered tools and exact authenticated routes', () => {
  const tools = [], routes = [], contexts = [], sections = [];
  const ctx = { on(){}, tools: { register: t => tools.push(t) }, connection: { fetch: { register: r => routes.push(r) } }, systemPrompt: { context: c => contexts.push(c), section: s => sections.push(s) }, sessionController: { resolveAgent: () => { throw new Error('not invoked'); } } };
  apply(ctx, { backendUrl: 'http://127.0.0.1:8768' });
  assert.deepEqual(tools.map(t => t.name), ['gis_status','gis_projects','gis_context','gis_vector','gis_source','gis_tools','gis_arcpy_status','gis_qgis_tools','gis_model','gis_run','gis_task','gis_import_geojson','gis_result']);
  assert.deepEqual(routes.map(r => r.path), ['/api/geospace/project-package','/api/geospace/wms','/api/geospace/engine','/api/geospace/status','/api/geospace/request','/api/geospace/download','/api/geospace/references','/api/geospace/context']);
  assert.deepEqual(routes.map(r=>r.methods),[['GET','POST'],['GET'],['GET'],['GET'],['POST'],['GET'],['POST'],['POST']]);
  assert.equal(contexts[0].text({}), '');
  assert.equal(contexts[0].text({ scope: {} }), '');
  assert.equal(sections[0].interpolate, false);
});

test('GIS source assistant actions use project-owned WMS references and preserve import retry keys',async t=>{
 const registered=[],old=globalThis.fetch;t.after(()=>{globalThis.fetch=old;});
 apply({on(){},tools:{register:value=>registered.push(value)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}},sessionController:{}},{backendUrl:'http://127.0.0.1:8768'});
 const calls=[];globalThis.fetch=async(url,options)=>{calls.push({url,body:options.body?JSON.parse(options.body):undefined});return {status:200,headers:new Headers({'content-type':'application/json'}),json:async()=>({ok:true})};};
 const source=registered.find(value=>value.name==='gis_source'),exec={signal:new AbortController().signal},root='http://127.0.0.1:8768/v1/projects/p/wms/connections';
 await source.execute({project_id:'p',action:'wms_list'},exec);assert.equal(calls.at(-1).url,root);
 await source.execute({project_id:'p',action:'wms_connect',name:'Public WMS',endpoint:'https://example.org/wms'},exec);assert.deepEqual(calls.at(-1).body,{name:'Public WMS',endpoint:'https://example.org/wms',version:'1.3.0'});
 await source.execute({project_id:'p',action:'wms_add',connection_id:'c',layer_name:'workspace:roads',name:'Roads',request_key:'stable'},exec);assert.equal(calls.at(-1).url,root+'/c/layers');assert.equal(calls.at(-1).body.request_key,'stable');
 for(const action of ['wms_disconnect','wms_reconnect']){await source.execute({project_id:'p',action,connection_id:'c'},exec);assert.equal(calls.at(-1).url,root+'/c/'+action.slice(4));}
 await assert.rejects(()=>source.execute({project_id:'p',action:'wms_add'},exec),/needs connection_id/);
 await assert.rejects(()=>source.execute({project_id:'p',action:'wms_reconnect',connection_id:'../../other'},exec),/GIS path/);
});

test('GeoServer assistant actions read scoped metadata and do not expose publication credentials',async t=>{
 const registered=[],old=globalThis.fetch;t.after(()=>{globalThis.fetch=old;});
 apply({on(){},tools:{register:value=>registered.push(value)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}},sessionController:{}},{backendUrl:'http://127.0.0.1:8768'});
 const calls=[];globalThis.fetch=async(url,options)=>{calls.push({url,body:options.body?JSON.parse(options.body):undefined});return {status:200,headers:new Headers({'content-type':'application/json'}),json:async()=>({ok:true})};};
 const source=registered.find(t=>t.name==='gis_source'),execution={signal:new AbortController().signal},root='http://127.0.0.1:8768/v1/projects/p/geoserver/connections';
 for(const [action,path] of [['geoserver_list',''],['geoserver_workspaces','/c/workspaces'],['geoserver_layers','/c/catalog'],['geoserver_wms_info','/c/wms-info']]){await source.execute({project_id:'p',action,connection_id:'c',workspace:'demo',layer_name:'roads'},execution);assert.equal(calls.at(-1).url,root+path);}
 await assert.rejects(()=>source.execute({project_id:'p',action:'geoserver_publish',connection_id:'c',workspace:'demo'},execution),/invalid arguments/);assert.equal(calls.length,4);
});
