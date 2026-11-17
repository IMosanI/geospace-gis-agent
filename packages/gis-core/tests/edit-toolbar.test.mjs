import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act,deferred} from './helpers/react-dom.mjs';
const Hook=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'useFeatureWorkspace');
const Panel=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'FeatureWorkspace');
const Commands=await compileComponent(new URL('../src/workbench/useFeatureWorkspace.tsx',import.meta.url),'FeatureCommands');
const original={type:'Feature',id:'line',properties:{score:1},geometry:{type:'LineString',coordinates:[[114,26],[114.001,26.001],[114.002,26.001]]}};
const reply=data=>({ok:true,json:async()=>({data})});
async function setup(t){
 const view=await domHarness();t.after(()=>view.cleanup());let state;
 const project={id:'p',view:{mode:'2d'},layers:[{id:'l',name:'line',visible:true,resource:{kind:'dataset',id:'r',version:'v1'}}]},contents={l:{kind:'vector',geojson:{type:'FeatureCollection',features:[structuredClone(original)]}}};
 function Harness(){state=Hook({project,contents,activeLayerId:'l',onActive(){},onRefresh(){},onAgent(){}});return React.createElement(React.Fragment,null,React.createElement(Commands,{state,project,activeLayerId:'l',onTable(){}}),React.createElement(Panel,{state,project,contents,activeLayerId:'l',onTable(){}}));}
 await view.render(React.createElement(Harness));await act(()=>state.select([{layerId:'l',index:0}]));await act(()=>state.beginEdit());
 return {...view,project,contents,get state(){return state;},toolbar(text){return [...view.container.querySelectorAll('[role="toolbar"] button')].find(b=>b.textContent===text);},close(){return view.click(view.container.querySelector('[role="dialog"] header button'));}};
}

test('closing edit panel retains an enabled reopen control and its typed attribute draft',async t=>{
 const v=await setup(t);await v.setInput(v.container.querySelector('[aria-label="编辑 score"]'),'42');await v.close();
 assert.equal(v.container.querySelector('[role="dialog"]'),null);
 assert.ok(v.toolbar('编辑面板'),'Editing must remain accessible after hiding its panel');assert.equal(v.toolbar('编辑面板').disabled,false);
 await v.click(v.toolbar('编辑面板'));assert.equal(v.container.querySelector('[aria-label="编辑 score"]').value,'42');
 assert.equal(v.contents.l.geojson.features[0].properties.score,1);
});
test('geometry can save from collapsed panel, blocks concurrent actions, and retries the same request after failure',async t=>{
 const v=await setup(t),pending=deferred(),calls=[];globalThis.fetch=async(url,options)=>{calls.push(JSON.parse(options.body));if(calls.length===1)return pending.promise;return reply({});};
 await v.close();await act(()=>v.state.geometry([{layerId:'l',index:0,geometry:{type:'LineString',coordinates:[[114,26],[114.0015,26.0015],[114.002,26.001]]}}]));
 assert.ok(v.toolbar('保存编辑'));assert.equal(v.toolbar('保存编辑').disabled,false);
 await v.click(v.toolbar('保存编辑'));assert.equal(calls.length,1);assert.equal(v.toolbar('取消编辑').disabled,true);assert.equal(v.toolbar('撤销修改').disabled,true);
 await act(()=>pending.reject(new Error('Temporary offline')));assert.match(v.container.textContent,/Temporary offline/);assert.equal(v.toolbar('保存编辑').disabled,false);
 await v.click(v.toolbar('保存编辑'));assert.equal(calls.length,2);assert.deepEqual(calls[0].body,calls[1].body);assert.deepEqual(calls[1].body.changes[0].feature.geometry.coordinates[1],[114.0015,26.0015]);assert.equal(v.state.edit,null);
});
test('collapsed editing retains undo and cancel without publishing changes',async t=>{
 const v=await setup(t);await v.close();await act(()=>v.state.geometry([{layerId:'l',index:0,geometry:{type:'LineString',coordinates:[[114,26],[115,27],[114.002,26.001]]}}]));
 assert.ok(v.toolbar('撤销修改'));await v.click(v.toolbar('撤销修改'));assert.deepEqual(v.state.changes,{});assert.equal(v.toolbar('保存编辑').disabled,true);
 await v.click(v.toolbar('取消编辑'));assert.equal(v.state.edit,null);assert.deepEqual(v.contents.l.geojson.features[0],original);
});
