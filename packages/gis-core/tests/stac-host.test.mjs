import test from 'node:test';
import assert from 'node:assert/strict';
import {apply} from './helpers/host.mjs';
test('Agent STAC operations use owned scene IDs, explicit range, stable retry key and common gateway',async t=>{
 const tools=[];apply({on(){},tools:{register:tool=>tools.push(tool)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}},sessionController:{}},{backendUrl:'http://127.0.0.1:8768'});
 const old=globalThis.fetch;t.after(()=>{globalThis.fetch=old;});const calls=[];
 globalThis.fetch=async(url,options)=>{calls.push({url,options,body:options.body?JSON.parse(options.body):undefined});return {status:200,headers:new Headers({'content-type':'application/json'}),json:async()=>({ok:true})};};
 const tool=tools.find(value=>value.name==='gis_source'),signal=new AbortController().signal;
 await tool.execute({project_id:'p',action:'stac_search',collection_id:'sentinel-2-l2a',datetime:'2024-01-01T00:00:00Z/2024-02-01T00:00:00Z',bbox:[114,22.5,114.02,22.52]},{signal});
 assert.equal(calls[0].url,'http://127.0.0.1:8768/v1/projects/p/stac/search');assert.equal(calls[0].body.collection,'sentinel-2-l2a');assert.equal(calls[0].options.signal,signal);
 await tool.execute({project_id:'p',action:'stac_list'},{signal});assert.equal(calls[1].url,'http://127.0.0.1:8768/v1/projects/p/stac/items');
 const input={project_id:'p',action:'stac_import',record_id:'scene',asset_keys:['red','nir'],bbox:[114,22.5,114.02,22.52],name:'Pixels',request_key:'stable'};
 await tool.execute(input,{signal});assert.equal(calls[2].body.request_key,'stable');assert.deepEqual(calls[2].body.asset_keys,['red','nir']);
 await assert.rejects(()=>tool.execute({...input,record_id:'../../arbitrary'},{signal}),/GIS path/);
 await assert.rejects(()=>tool.execute({project_id:'p',action:'stac_search'},{signal}),/needs collection_id/);
 assert.equal(calls.length,3);
});
