import test from 'node:test';
import assert from 'node:assert/strict';
import {validateCall} from '../src/gateway.mjs';
import {getPublicVectors} from '../src/public-vectors.mjs';
import {apply} from './helpers/host.mjs';

test('public vectors use project-scoped POST actions and send no arbitrary endpoint or sketch to models',async()=>{
 const calls=[];
 const api={data:async input=>{calls.push(validateCall(input));return {feature_count:5,sketch:{path:'large'}}}};
 const result=await getPublicVectors(api,{project_id:'p',action:'preview',category:'roads',bbox:[0,0,1,1],endpoint:'untrusted'});
 assert.deepEqual(result,{feature_count:5});
 assert.equal(calls[0].path,'/v1/projects/p/vectors/preview');
 assert.deepEqual(JSON.parse(calls[0].encoded),{category:'roads',bbox:[0,0,1,1]});
 await assert.rejects(getPublicVectors(api,{project_id:'p',action:'execute'}));
 assert.throws(()=>validateCall({path:calls[0].path}));
 assert.throws(()=>validateCall({method:'POST',path:'/v1/projects/p/vectors/query'}));
 for(const action of ['search','import'])validateCall({method:'POST',path:'/v1/projects/p/vectors/'+action});
});
test('native assistant exposes search, preview and snapshot publication',()=>{
 const tools=[];
 apply({on(){},tools:{register:t=>tools.push(t)},connection:{fetch:{register(){}}},systemPrompt:{context(){},section(){}},sessionController:{}},{backendUrl:'http://127.0.0.1:8768'});
 const tool=tools.find(t=>t.name==='gis_vector');
 assert.deepEqual(tool.parameters.properties.action.enum,['search','preview','import']);
 assert.ok(tool.parameters.properties.category.enum.includes('waterways'));
});

test('map attribution uses a fixed copyright URL, independent of incoming HTML',async()=>{
 const {vectorAttribution}=await import('../src/workbench/wmsTiles.mjs');
 assert.equal(vectorAttribution({}),undefined);
 const text=vectorAttribution({provenance:{provider:'OpenStreetMap',attribution:'<img src="remote.invalid">'}});
 assert.match(text,/openstreetmap.org\/copyright/);
 assert.doesNotMatch(text,/remote.invalid/);
});

async function panel(t){
 const {compileComponent,domHarness,React}=await import('./helpers/react-dom.mjs');
 const AgentVectors=await compileComponent(new URL('../src/workbench/AgentVectors.tsx',import.meta.url),'AgentVectors');
 const v=await domHarness();t.after(()=>v.cleanup());
 const button=label=>[...v.container.querySelectorAll('button')].find(el=>el.textContent===label);
 const field=label=>v.container.querySelector('[aria-label="'+label+'"]')||[...v.container.querySelectorAll('label')].find(l=>l.textContent===label)?.querySelector('input');
 await v.render(React.createElement(AgentVectors,{project:{id:'p',layers:[]},contents:{},port:null,onAdded:async()=>{},map(){}}));
 return {...v,button,field};
}
const response=(data,status=200)=>Response.json({data,status});
test('invalid rectangle is caught before fetching and an abandoned request cannot replace a newer result',async t=>{
 const v=await panel(t);
 await v.click(v.button('道路'));
 await v.click(v.button('矩形范围'));
 for(const [label,value] of Object.entries({'西界经度':'114','南界纬度':'25','东界经度':'110','北界纬度':'26'}))await v.setInput(v.field(label),value);
 assert.equal(v.button('预览数据').disabled,true);
 assert.match(v.container.textContent,/西界须小于东界/);
 await v.setInput(v.field('东界经度'),'115');
 const {act,deferred}=await import('./helpers/react-dom.mjs');
 const request=deferred();let signal;
 globalThis.fetch=async(url,opts)=>{signal=opts.signal;return request.promise};
 await v.click(v.button('预览数据'));
 await v.click(v.button('取消查询'));
 assert.equal(signal.aborted,true);
 assert.equal(v.button('预览数据').disabled,false);
 await act(async()=>request.resolve(response({name:'迟到的响应'})));
 assert.equal(v.container.querySelector('.ga-vector-card'),null);
});
test('reselecting the active category keeps the snapshot, expired imports offer a single refresh',async t=>{
 const v=await panel(t);
 const calls=[];
 globalThis.fetch=async(url,opts)=>{
   const action=JSON.parse(opts.body).path.split('/').at(-1);
   calls.push(action);
   if(action==='search')return response({places:[{name:'赣州市',relation_id:18,bbox:[114,25,115,26]}]});
   if(action==='import')return response({detail:'过期'},410);
   return response({preview_id:'test',name:'验证图层',expires_in_seconds:900,geometry_types:['Polygon'],feature_count:1,
     provenance:{osm_timestamps:['2026-01-01T00:00:00Z']},admin_levels:{},sample_names:[],bbox:[114,25,115,26],fields:['name']});
 };
 await v.setInput(v.field('地名或区划代码'),'赣州市');await v.click(v.button('查找行政区'));
 await v.click(v.button('预览数据'));await v.click(v.button('行政区边界'));
 await v.click(v.button('加入当前工程'));
 assert.equal(v.button('加入当前工程'),undefined);
 await v.click(v.button('刷新数据'));
 assert.ok(v.button('加入当前工程'));
 assert.deepEqual(calls,['search','preview','import','preview']);
});
