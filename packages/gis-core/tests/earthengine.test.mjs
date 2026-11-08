import test from 'node:test';
import assert from 'node:assert/strict';
import {validateCall} from '../src/gateway.mjs';
import {apply} from './helpers/host.mjs';
import {graphIssues,displayGraph,importGraph} from '../src/workbench/modelBuilder/graph.mjs';

test('GEE gateway permits bounded read/search surfaces and rejects arbitrary cloud URLs',()=>{
 for(const path of ['/v1/earthengine/catalog','/v1/projects/p/gee/scenes'])assert.doesNotThrow(()=>validateCall({path}));
 assert.doesNotThrow(()=>validateCall({method:'POST',path:'/v1/projects/p/gee/search',body:{}}));
 for(const path of ['/v1/earthengine/execute','/v1/projects/p/gee/export','/v1/earthengine/catalog?token=secret','https://earthengine.googleapis.com'])assert.throws(()=>validateCall({path}));
});

test('assistant GEE discovery uses registered service and no supplied endpoint or credential',async t=>{
 const registered=[],ctx={on(){},tools:{register:tool=>registered.push(tool)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}},sessionController:{}};
 apply(ctx,{backendUrl:'http://127.0.0.1:8768'});
 const old=globalThis.fetch;t.after(()=>{globalThis.fetch=old;});const calls=[];
 globalThis.fetch=async(url,options)=>{calls.push({url,body:options.body&&JSON.parse(options.body)});return {status:200,headers:new Headers({'content-type':'application/json'}),json:async()=>url.endsWith('/catalog')?{datasets:[{id:'registered',name:'Sentinel-2',aliases:['ndvi']}] }:{scenes:[]}};};
 const tool=registered.find(t=>t.name==='gis_source'),exec={signal:new AbortController().signal};
 const catalog=await tool.execute({project_id:'p',action:'gee_catalog',search:'NDVI'},exec);assert.equal(catalog.datasets[0].id,'registered');
 await tool.execute({project_id:'p',action:'gee_search',collection_id:'registered',datetime:'2024-06-01/2024-06-08',bbox:[24,60,25,61],endpoint:'https://untrusted.invalid'},exec);
 assert.deepEqual(calls[1].body,{collection_id:'registered',start:'2024-06-01',end:'2024-06-08',bbox:[24,60,25,61],limit:5});
 assert.ok(calls.every(c=>c.url.startsWith('http://127.0.0.1:8768/')));
 await assert.rejects(()=>tool.execute({project_id:'p',action:'gee_search',collection_id:'registered',datetime:'2024-06-01/..',bbox:[24,60,25,61]},exec),/interval/);
 assert.equal(calls.length,2);
});

test('cloud model fixed reference imports and links its raster output to local statistics',()=>{
 const graph=displayGraph({version:1,name:'cloud model',nodes:[{id:'cloud',kind:'tool',label:'Cloud NDVI',tool_id:'earthengine.ndvi',implementation_id:'earthengine',parameters:{scene:{kind:'gee-scene',id:'scene',version:'v1'}}},{id:'stats',kind:'tool',label:'Statistics',tool_id:'raster.stats',parameters:{}},{id:'out',kind:'output',label:'Result'}],edges:[{id:'e1',source:'cloud',target:'stats',target_port:'source'},{id:'e2',source:'stats',target:'out',target_port:'source'}]});
 assert.doesNotThrow(()=>importGraph(JSON.stringify(graph)));
 assert.deepEqual(graphIssues(graph,[{id:'earthengine.ndvi',output_type:'raster',ports:[{name:'scene',kind:'cloud',required:true}]},{id:'raster.stats',output_type:'raster',ports:[{name:'source',kind:'raster',required:true}]}]),[]);
});

test('cloud model inspector retains its bound scene and exposes the query for human review',async t=>{
 const {compileComponent,domHarness,React}=await import('./helpers/react-dom.mjs');
 const Inspector=await compileComponent(new URL('../src/workbench/modelBuilder/ModelInspector.tsx',import.meta.url),'ModelInspector');
 const v=await domHarness();t.after(()=>v.cleanup());
 const ref={kind:'gee-scene',id:'scene',version:'v1'},scene={id:'scene',scene_id:'Registered-scene',reference:ref,scene_cloud_percent:1,query:{start:'2024-06-01',end:'2024-06-08',bbox:[24,60,25,61]},projection:{crs:'EPSG:32635'}};
 const node={id:'cloud',kind:'tool',label:'NDVI',tool_id:'earthengine.ndvi',parameters:{scene:ref}};
 await v.render(React.createElement(Inspector,{node,graph:{nodes:[node],edges:[]},catalog:[{id:node.tool_id,input_schema:{properties:{}},ports:[{name:'scene',kind:'cloud',required:true}]}],project:{layers:[],earthengine_scenes:[scene]},contents:{},issues:[],onChange(){}}));
 assert.equal(v.container.querySelector('[aria-label="模型云端场景"]').value,'scene');
 assert.ok(v.container.textContent.includes('2024-06-01'));assert.ok(v.container.textContent.includes('24, 60, 25, 61'));assert.ok(v.container.textContent.includes('EPSG:32635'));
});
