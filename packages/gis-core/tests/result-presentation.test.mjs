import test from 'node:test';
import assert from 'node:assert/strict';
import {revealResult} from '../src/workbench/resultPresentation.mjs';
function fixture({empty=false,switched=false}={}){
 let project={id:'p',revision:1,layers:[{id:'cover',visible:true,style:{opacity:1}},{id:'result',visible:false,style:{opacity:0,color:'#123456'}}]},calls=[];
 const api=async(method,path,body)=>{calls.push({method,path,body});if(method==='GET')return path.endsWith('/content')?{kind:'vector',geojson:{type:'FeatureCollection',features:empty?[]:[{type:'Feature',geometry:{type:'Point',coordinates:[114,22]}}]}}:structuredClone(project);
 assert.equal(body.revision,project.revision);
 if(path.endsWith('/layers/result'))project.layers[1]={...project.layers[1],...body};else project.layers=body.layer_order.map(id=>project.layers.find(l=>l.id===id));
 project.revision++;return structuredClone(project);};
 return {calls,run:()=>revealResult(api,'p','result',()=>!switched)};
}
test('view result restores hidden zero-opacity layer and raises it above opaque cover',async()=>{const f=fixture(),r=await f.run();assert.equal(r.project.layers[0].id,'result');assert.equal(r.project.layers[0].visible,true);assert.equal(r.project.layers[0].style.opacity,0.7);assert.equal(r.project.layers[0].style.color,'#123456');assert.equal(f.calls.filter(c=>c.method==='PATCH').length,2);});
test('empty successful query returns explanation without changing visibility or order',async()=>{const f=fixture({empty:true});assert.equal((await f.run()).empty,true);assert.equal(f.calls.filter(c=>c.method==='PATCH').length,0);});
test('project switch prevents result viewing from writing old project',async()=>{const f=fixture({switched:true});await assert.rejects(f.run,/工程已切换/);assert.equal(f.calls.length,1);});
test('missing output layer is reported rather than silently fitting nothing',async()=>{await assert.rejects(()=>revealResult(async()=>({layers:[]}), 'p','gone'),/已移除/);});
