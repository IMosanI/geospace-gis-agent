import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';
const mockMap={name:'map-without-webgl',setup(build){build.onResolve({filter:/^\.\/MapPane$/},()=>({path:'map',namespace:'test-map'}));build.onLoad({filter:/.*/,namespace:'test-map'},()=>({contents:"export const MapPane=()=>null;",loader:'js'}));}};
const Workbench=await compileComponent(new URL('../src/workbench/Workbench.tsx',import.meta.url),'Workbench',[mockMap]);
test('assistant remains mounted while changing tabs, hiding panels and project view updates',async t=>{
 const v=await domHarness();t.after(()=>v.cleanup());const previous=globalThis.ResizeObserver;
 globalThis.ResizeObserver=class{observe(){}disconnect(){}};t.after(()=>{if(previous===undefined)delete globalThis.ResizeObserver;else globalThis.ResizeObserver=previous;});
 Object.defineProperty(v.window.HTMLElement.prototype,'clientWidth',{get:()=>1000});Object.defineProperty(v.window.HTMLElement.prototype,'clientHeight',{get:()=>600});
 const project={id:'p',name:'GIS',revision:1,layers:[],view:{center:[100,30],zoom:9,basemap:'blank',crs:'EPSG:4326',mode:'2d'}};
 globalThis.fetch=async(_url,options)=>{if(_url==='/api/geospace/status')return {ok:true,status:200,json:async()=>({state:'ready',message:'connected'})};const call=JSON.parse(options.body);const data=call.path==='/health'?{}:call.path==='/v1/projects'?{projects:[project]}:call.path==='/v1/tools'?{tools:[]}:call.path.endsWith('/tasks')?{tasks:[]}:project;return {ok:true,json:async()=>({media_type:'application/json',data})};};
 let mounts=0,unmounts=0;
 function Assistant(){React.useEffect(()=>{mounts++;return()=>{unmounts++;};},[]);return React.createElement('div',{'data-test-chat':true},'preserved chat');}
 const renderAssistant=()=>React.createElement(Assistant);
 await v.render(React.createElement(Workbench,{renderAssistant}));assert.equal(mounts,1);
 await act(async()=>{[...v.container.querySelectorAll('button')].find(button=>button.textContent==='图层样式').click();});assert.equal(v.container.querySelector('.gs-assistant-content').hidden,true);assert.equal(unmounts,0);
 await act(async()=>v.container.querySelector('[aria-label="切换GIS助手栏"]').click());assert.equal(v.container.querySelector('.gs-right').style.display,'none');assert.equal(unmounts,0);
 await act(async()=>v.container.querySelector('[aria-label="切换GIS助手栏"]').click());
 await act(async()=>{[...v.container.querySelectorAll('button')].find(button=>button.textContent==='GIS 助手').click();});assert.equal(v.container.querySelector('.gs-assistant-content').hidden,false);assert.equal(mounts,1);
 await v.render(null);assert.equal(unmounts,1);
});
