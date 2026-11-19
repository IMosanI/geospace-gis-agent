import test from 'node:test';
import assert from 'node:assert/strict';
import {compileComponent,domHarness,React,act,deferred} from './helpers/react-dom.mjs';
import {extensionEnabled,extensionSnapshot,toolExtensionEnabled} from '../src/workbench/extensions.mjs';

const ids=['data.catalog','data.online','data.stac','data.postgis','vector.analysis','vector.operations','raster.analysis','insar.analysis','map.cartography','terrain.analysis','spectral.analysis','qgis.processing','map.globe','map.wms','publish.geoserver','workflow.models','workspace.packages','workspace.drawing','assistant.gis'];
const snapshot=(revision,disabled=[])=>({revision,extensions:ids.map(id=>({id,enabled:!disabled.includes(id),tool_ids:id==='vector.analysis'?['vector.buffer']:[]}))});
const mocks={name:'native-extension-components',setup(build){
 build.onResolve({filter:/^\.\/(MapPane|OnlineSourcesDialog|ModelBuilder|DrawingPanel|ToolDialog|ToolboxWindow|BrowserTaskQueue)$/},args=>({path:args.path.split('/').at(-1),namespace:'native-ui'}));
 build.onResolve({filter:/^\.\/modelBuilder\/ModelBuilder$/},()=>({path:'ModelBuilder',namespace:'native-ui'}));
 build.onLoad({filter:/.*/,namespace:'native-ui'},({path})=>({contents:`import React from 'react';export function ${path}(props){${path==='MapPane'?`return <div data-map-mode={props.project.view.mode} data-map-pitch={props.project.view.pitch}><button data-map-move onClick={()=>props.onView([105,31],6,{bearing:0,pitch:0})}>move map</button></div>;`:path==='ToolboxWindow'?`return <section data-feature="${path}">{props.tools.map(tool=><button key={tool.id} onClick={()=>props.onRun(tool)}>{tool.name}</button>)}</section>;`:path==='BrowserTaskQueue'?`return <div data-background-tasks={props.tasks.length}/>;`:`return <section data-feature="${path}">${path}</section>;`}}`,loader:'jsx'}));
}};
const Workbench=await compileComponent(new URL('../src/workbench/Workbench.tsx',import.meta.url),'Workbench',[mocks]);
const layer={id:'layer',name:'历史图层',visible:true,resource:{kind:'dataset',id:'dataset',version:'1'},style:{color:'#123456',opacity:1,outline:'#000000',width:1}};
const project={id:'p',name:'保留工程',revision:1,layers:[layer],view:{center:[100,30],zoom:9,basemap:'blank',crs:'EPSG:3857',mode:'3d',pitch:45,bearing:20}};
const tool={id:'vector.buffer',name:'Buffer',module_id:'vector.analysis',input_schema:{},version:'1'};
const task={id:'task',status:'running',request:{tool_id:'vector.buffer',output_name:'已接受任务'}};

async function setup(t,initial=snapshot(1),taskList=[task]){
 const v=await domHarness(),prior=globalThis.ResizeObserver;
 globalThis.ResizeObserver=class{observe(){}disconnect(){}};
 Object.defineProperty(v.window.HTMLElement.prototype,'clientWidth',{get:()=>1000});Object.defineProperty(v.window.HTMLElement.prototype,'clientHeight',{get:()=>600});
 t.after(async()=>{await v.cleanup();if(prior===undefined)delete globalThis.ResizeObserver;else globalThis.ResizeObserver=prior;});
 let current=initial;const calls=[],signals=[];
 globalThis.fetch=async(url,options)=>{
  if(url==='/api/geospace/extensions'){signals.push(options.signal);return typeof current==='function'?current(options):{ok:current!==null,status:current===null?404:200,json:async()=>current};}
  if(url==='/api/geospace/status')return {ok:true,json:async()=>({state:'ready',service:{features:['project_packages','wms','geoserver_publishing','stac_pixels']}})};
  const call=JSON.parse(options.body);calls.push(call);
  const data=call.path==='/v1/projects'?{projects:[project]}:call.path==='/v1/tools'?{tools:[tool]}:call.path.startsWith('/v1/artifacts/')?{rows:[{name:'历史查询值'}],columns:['name'],returned_rows:1}:call.path.endsWith('/resource-status')?{layers:[]}:call.path.endsWith('/content')?{kind:'vector',descriptor:{},geojson:{type:'FeatureCollection',features:[]}}:call.path.endsWith('/tasks')?{tasks:taskList}:project;
  return {ok:true,json:async()=>({status:200,data})};
 };
 const renderAssistant=()=>React.createElement('div',{'data-native-chat':true},'会话');
 await v.render(React.createElement(Workbench,{renderAssistant}));
 return {...v,calls,signals,button:text=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text||b.getAttribute('aria-label')===text),async update(next){current=next;await act(async()=>{v.window.dispatchEvent(new v.window.Event('focus'));});}};
}

test('legacy and malformed snapshots preserve availability; native tool ownership controls forms',()=>{
 for(const value of [undefined,null,{}, {revision:1,extensions:[{}]}, {revision:1,extensions:[{id:'unknown',enabled:true}]}]){assert.equal(extensionSnapshot(value),null);assert.equal(extensionEnabled(value,'assistant.gis'),true);}
 assert.equal(extensionEnabled(snapshot(1,['assistant.gis']),'assistant.gis'),false);
 assert.equal(toolExtensionEnabled(snapshot(1,['vector.analysis']),{id:'vector.buffer'}),false);
 assert.equal(toolExtensionEnabled(snapshot(1,['vector.analysis']),tool),false);
});

test('native switches close feature forms, retain tasks and layers, and restore availability without changing the 3D camera',async t=>{
 const v=await setup(t);
 for(const name of ['任务与成果','空间数据库','在线要素服务','地理建模','工程与设置','地图面板','分析工具箱','Buffer'])await v.click(v.button(name));
 assert.ok(v.container.querySelector('[data-feature="OnlineSourcesDialog"]'));assert.ok(v.container.querySelector('[data-feature="ModelBuilder"]'));assert.ok(v.container.querySelector('[data-feature="ToolDialog"]'));
 const toolReads=v.calls.filter(call=>call.path==='/v1/tools').length;
 const disabled=ids.filter(id=>id!=='data.catalog');await v.update(snapshot(2,disabled));
 assert.equal(v.button('在线要素服务').disabled,true);assert.match(v.button('在线要素服务').title,/扩展管理/);
 for(const feature of ['OnlineSourcesDialog','ModelBuilder','ToolDialog'])assert.equal(v.container.querySelector(`[data-feature="${feature}"]`),null);
 for(const name of ['STAC 遥感目录','GeoServer / WMS','GeoServer 发布','PostGIS 空间数据库','绘制','QGIS 工具库','专题图制作','打开工程包…'])assert.equal(v.button(name).disabled,true,name);
 if(v.button('分析工具箱').getAttribute('aria-pressed')==='true')await v.click(v.button('分析工具箱'));
 assert.equal(v.container.querySelector('[data-native-chat]'),null);assert.ok(v.container.textContent.includes('已接受任务'));assert.ok(v.container.textContent.includes('历史图层'));
 assert.equal(v.container.querySelector('[data-background-tasks]').dataset.backgroundTasks,'1');
 assert.equal(v.container.querySelector('[data-map-mode]').dataset.mapMode,'2d');assert.equal(v.container.querySelector('option[value="3d"]').disabled,true);
 await v.click(v.container.querySelector('[data-map-move]'));await act(async()=>{await new Promise(resolve=>setTimeout(resolve,550));});
 assert.equal(v.calls.some(call=>call.method==='PATCH'),false);assert.equal(v.calls.some(call=>call.path.endsWith('/cancel')),false);
 assert.ok(v.calls.filter(call=>call.path==='/v1/tools').length>toolReads);
 await v.update(snapshot(3));assert.equal(v.button('在线要素服务').disabled,false);assert.ok(v.container.querySelector('[data-native-chat]'));
 assert.equal(v.container.querySelector('[data-map-mode]').dataset.mapMode,'3d');assert.equal(v.container.querySelector('[data-map-pitch]').dataset.mapPitch,'45');
 assert.equal(v.container.querySelector('[data-feature="OnlineSourcesDialog"]'),null);await v.click(v.button('在线要素服务'));assert.ok(v.container.querySelector('[data-feature="OnlineSourcesDialog"]'));
 assert.equal(v.container.querySelector('[aria-label="选择GIS工程"]').value,'p');
});

test('older snapshots cannot overwrite newer focus refreshes and unmount aborts pending reads',async t=>{
 const v=await setup(t),older=deferred(),newer=deferred();
 await v.click(v.button('空间数据库'));
 await v.update(()=>older.promise);await v.update(()=>newer.promise);
 await act(async()=>{newer.resolve({ok:true,json:async()=>snapshot(3,['data.online'])});await newer.promise;});
 assert.equal(v.button('在线要素服务').disabled,true);
 await act(async()=>{older.resolve({ok:true,json:async()=>snapshot(2)});await older.promise;});assert.equal(v.button('在线要素服务').disabled,true);
 const pending=deferred();await v.update(()=>pending.promise);const signal=v.signals.at(-1);await v.render(null);assert.equal(signal.aborted,true);
});

test('a host without native extension snapshots leaves the legacy workbench connected',async t=>{
 const v=await setup(t,null);await v.click(v.button('空间数据库'));assert.equal(v.button('在线要素服务').disabled,false);assert.ok(v.container.querySelector('[data-native-chat]'));assert.equal(v.container.querySelector('[role="alert"]'),null);
});

test('disabled PostGIS keeps historical tables and downloads without exposing query forms',async t=>{
 const v=await setup(t,snapshot(1,['data.postgis','assistant.gis']),[{...task,status:'succeeded',artifact_id:'saved-query',request:{tool_id:'db.query',output_name:'历史查询'}}]);
 await v.click(v.button('任务与成果'));await v.click(v.button('查看表格'));
 assert.ok(v.container.querySelector('[aria-label="数据库任务成果"]'));assert.ok(v.container.textContent.includes('历史查询值'));
 assert.equal(v.container.querySelector('[aria-label="PostGIS数据库"]'),null);assert.ok(v.button('下载成果'));
 assert.equal(v.calls.some(call=>call.method!=='GET'),false);
});
