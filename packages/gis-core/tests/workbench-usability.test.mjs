import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {compileComponent, domHarness, React, act} from './helpers/react-dom.mjs';
import {mapLayerKey} from '../src/workbench/stableMapLayers.mjs';
const mockMap={name:'map',setup(build){build.onResolve({filter:/^\.\/MapPane$/},()=>({path:'map',namespace:'mock'}));build.onLoad({filter:/.*/,namespace:'mock'},()=>({contents:"import React from 'react';export const MapPane=({onRasterLegend,onCoordinates,onView,project,selection})=>React.createElement('canvas',{'data-map-instance':true,ref:node=>{if(node)Object.assign(node,{reportLegend:onRasterLegend,reportCoordinates:onCoordinates,saveView:onView,mapProject:project,mapSelection:selection});}});",loader:'js'}));}};
const Workbench=await compileComponent(new URL('../src/workbench/Workbench.tsx',import.meta.url),'Workbench',[mockMap]);
const project=id=>({id,name:id,revision:1,layers:[],view:{center:[100,30],zoom:9,basemap:'blank',crs:'EPSG:4326',mode:'2d'}});
const tasks=[{id:'python',status:'queued',request:{tool_id:'python.run',output_name:'核对学校数据',input:{code:'result = 42'}},execution:{confirmed:false}}];
async function setup(t,width=1000){
  const v=await domHarness(); t.after(()=>v.cleanup());
  const previous=globalThis.ResizeObserver;globalThis.ResizeObserver=class{observe(){}disconnect(){}};
  t.after(()=>{if(previous===undefined)delete globalThis.ResizeObserver;else globalThis.ResizeObserver=previous;});
  Object.defineProperty(v.window.HTMLElement.prototype,'clientWidth',{get:()=>width});Object.defineProperty(v.window.HTMLElement.prototype,'clientHeight',{get:()=>600});
  globalThis.fetch=async(url,options)=>{
    if(url==='/api/geospace/status')return {ok:true,status:200,json:async()=>({state:'ready',message:'connected'})};
    const call=JSON.parse(options.body);
    const data=call.path==='/v1/projects'?{projects:[project('p'),project('q')]}:call.path==='/v1/tools'?{tools:[]}:call.path==='/v1/source-adapters'?{adapters:[]}:call.path.endsWith('/sources')?{sources:[]}:call.path.endsWith('/python/environment')?{python_version:'3.12',packages:{}}:call.path.endsWith('/tasks')?{tasks:call.path.includes('/p/')?tasks:[]}:project(call.path.endsWith('/q')?'q':'p');
    return {ok:true,json:async()=>({media_type:'application/json',data})};
  };
  return v;
}
test('pointer coordinates update inside a shrinkable track with scale and CRS always mounted',async t=>{
  const v=await setup(t,616);
  await v.render(React.createElement(Workbench,{renderAssistant:()=>null}));
  const doc=v.container.ownerDocument,style=doc.createElement('style');
  style.textContent=await readFile(new URL('../src/workbench/layout.css',import.meta.url),'utf8');
  doc.head.append(style);
  const footer=v.container.querySelector('.gs-map-status');
  const readout=footer.querySelector('[aria-label="鼠标坐标"]'),group=readout.parentElement;
  const scale=group.querySelector('[aria-label="地图比例尺"]'),crs=group.querySelector('button');
  assert.equal(v.window.getComputedStyle(footer).display,'grid');
  assert.match(v.window.getComputedStyle(group).gridTemplateColumns,/^minmax\(0,\s*1fr\) auto auto$/);
  for(const value of ['','-20037508.343 / 20037508.343 m','-179.999999°, 84.999999°','']){
    v.container.querySelector('[data-map-instance]').reportCoordinates(value);
    assert.equal(readout.textContent,value);
    assert.equal(scale.nextElementSibling,crs);
    assert.equal(crs.textContent,'EPSG:4326');
  }
});

test('saving a pan updates the camera without reloading layers or rebuilding the selection',async t=>{
  const v=await setup(t);
  const layer={id:'points',name:'Points',visible:true,resource:{kind:'dataset',id:'d',version:'1'},style:{opacity:1,color:'#ff0000'}};
  let saved={...project('p'),layers:[layer]},patches=0;
  const base=globalThis.fetch;
  globalThis.fetch=async(url,options)=>{
    if(url==='/api/geospace/status')return base(url,options);
    const {path,method,body}=JSON.parse(options.body);
    let data;
    if(path==='/v1/projects/p'&&method==='PATCH'){
      patches++;
      saved={...saved,revision:saved.revision+1,view:body.view};
      data=saved;
    }else if(path==='/v1/projects/p')data=saved;
    else if(path.endsWith('/content'))data={kind:'vector',geojson:{type:'FeatureCollection',features:[]}};
    else return base(url,options);
    return {ok:true,json:async()=>({data:structuredClone(data)})};
  };
  await v.render(React.createElement(Workbench,{renderAssistant:()=>null}));
  const map=v.container.querySelector('[data-map-instance]');
  const layers=map.mapProject.layers,selection=map.mapSelection;
  assert.equal(layers[0].id,'points');
  await act(async()=>{
    map.saveView([102,32],10);
    await new Promise(resolve=>setTimeout(resolve,560));
  });
  assert.equal(patches,1);
  assert.deepEqual(map.mapProject.view.center,[102,32]);
  assert.equal(map.mapProject.layers,layers);
  assert.equal(map.mapSelection,selection);
});

test('primary workflow opens upload and task results; task filters reset on project switch without remounting chat',async t=>{
  const v=await setup(t);let mounts=0;
  function Assistant(){React.useEffect(()=>{mounts++;},[]);return React.createElement('textarea',{'aria-label':'test chat',defaultValue:'保留的草稿'});}
  await v.render(React.createElement(Workbench,{renderAssistant:()=>React.createElement(Assistant)}));
  assert.ok(v.container.querySelector('[aria-label="空工程引导"]'));
  let uploads=0;v.container.querySelector('input[type=file]').click=()=>uploads++;
  await v.click(v.container.querySelector('.gs-workspace-actions .gs-primary'));assert.equal(uploads,1);
  await v.click(v.container.querySelector('[aria-label="切换GIS助手栏"]'));
  const map=v.container.querySelector('[data-map-instance]'),chat=v.container.querySelector('[aria-label="test chat"]');
  for(const name of ['空间数据库','地理建模','专题图制作','任务与成果','地图面板','任务与成果']){
    await v.click(v.container.querySelector(`.gs-sidebar [aria-label="${name}"]`));
    assert.equal(v.container.querySelector('.gs-sidebar [aria-current=page]').getAttribute('aria-label'),name);
    assert.equal(v.container.querySelector('[data-map-instance]'),map);
    assert.equal(v.container.querySelector('[aria-label="test chat"]'),chat);
    assert.equal(v.container.querySelector('[aria-label="地图工作区"]').hidden,name!=='地图面板');
  }
  await v.setInput(v.container.querySelector('[aria-label="搜索任务与成果"]'),'核对');
  await v.click([...v.container.querySelectorAll('.gs-task button')].find(b=>b.textContent==='查看代码并确认'));
  assert.equal(v.container.querySelector('[aria-label="Python代码"]').value,'result = 42');
  const python=v.container.querySelector('[role="region"][aria-label="Python GIS"]');
  assert.ok(python.closest('.gs-tasks-workspace'));
  assert.equal(python.querySelector('.gs-floating-header, [aria-label="关闭Python GIS"]'),null);
  const select=v.container.querySelector('[aria-label="选择GIS工程"]');select.value='q';
  await v.event(select,new v.window.Event('change',{bubbles:true}));
  assert.equal(v.container.querySelector('[aria-label="搜索任务与成果"]').value,'');assert.equal(v.container.querySelectorAll('.gs-task').length,0);
  assert.equal(v.container.querySelector('[aria-label="Python代码"]'),null);
  assert.equal(v.container.querySelector('[aria-label="test chat"]').value,'保留的草稿');assert.equal(mounts,1);
});
test('online sources remain inside the data workspace and never acquire modal focus',async t=>{
  const v=await setup(t);
  await v.render(React.createElement(Workbench,{renderAssistant:()=>null}));
  await v.click(v.container.querySelector('.gs-sidebar [aria-label="空间数据库"]'));
  const source=[...v.container.querySelectorAll('.gs-source-navigation button')].find(button=>button.textContent==='在线要素服务');
  await v.click(source);
  const panel=v.container.querySelector('section[aria-labelledby="gs-online-title"]');
  assert.ok(panel.closest('.gs-data-workspace'));
  assert.equal(panel.getAttribute('role'),'region');
  assert.ok(panel.querySelector('[aria-label="在线服务地址"]'));
  assert.equal(panel.querySelector('.gs-floating-header,.gs-panel-close'),null);
  assert.equal(v.modalCalls.length,0);
  await v.click(v.container.querySelector('.gs-sidebar [aria-label="地图面板"]'));
  assert.equal(panel.closest('.gs-workspace-page').hidden,true);
  await v.click(v.container.querySelector('.gs-sidebar [aria-label="空间数据库"]'));
  assert.equal(panel.closest('.gs-workspace-page').hidden,false);
});
test('mobile navigation opens tasks and keeps the assistant dismissible',async t=>{
  const v=await setup(t,390);
  await v.render(React.createElement(Workbench,{renderAssistant:()=>null}));
  assert.equal(v.container.querySelector('.gs-right').hidden,true);
  await v.click(v.container.querySelector('.gs-mobile-navigation'));
  assert.equal(v.container.querySelector('.gs-sidebar').dataset.drawer,'true');
  await v.click(v.container.querySelector('.gs-sidebar [aria-label="任务与成果"]'));
  assert.equal(v.container.querySelector('.gs-sidebar').dataset.drawer,'false');
  assert.equal(v.container.querySelector('[aria-label="任务与成果工作区"]').hidden,false);
  await v.click(v.container.querySelector('[aria-label="切换GIS助手栏"]'));
  assert.equal(v.container.querySelector('.gs-right').hidden,false);
  await v.click(v.container.querySelector('[aria-label="隐藏GIS助手栏"]'));
  assert.equal(v.container.querySelector('.gs-right').hidden,true);
});

test('map legend stays below the map and only accepts the displayed raster preview',async t=>{
  const v=await setup(t);
  const style={mode:'single',band:3};
  const layer={id:'image',name:'遥感影像样本',visible:true,
    resource:{kind:'raster',id:'sample',version:'v2'},style:{color:'#224466',opacity:1,raster:style}};
  const sample={...project('p'),layers:[layer]};
  const content={kind:'raster',descriptor:{bands:[{index:3,unit:'m'}]},
    bounds:[100,30,101,31],preview_url:'/v1/projects/p/layers/image/preview.png',preview_raster_style:style};
  globalThis.fetch=async(url,options)=>{
    if(url==='/api/geospace/status')return {ok:true,status:200,json:async()=>({state:'ready'})};
    const {path}=JSON.parse(options.body);
    const data=path==='/v1/projects'?{projects:[sample]}:path==='/v1/tools'?{tools:[]}:
      path.endsWith('/tasks')?{tasks:[]}:path.endsWith('/content')?content:sample;
    return {ok:true,json:async()=>({data})};
  };
  await v.render(React.createElement(Workbench,{renderAssistant:()=>null}));
  const map=v.container.querySelector('[data-map-instance]');
  const legend=v.container.querySelector('[aria-label="地图图例"]');
  const ramp={minimum:2,maximum:17,gamma:1,colors:[[0,0,0],[255,255,255]]};
  const key=mapLayerKey(layer,content,sample.view.crs);
  assert.equal(legend.hidden,true);
  await act(async()=>map.reportLegend(layer.id,key,ramp));
  assert.equal(legend.hidden,false);
  assert.match(legend.querySelector('[aria-label="单波段栅格图例"]').textContent,/17 m/);
  assert.equal(legend.parentElement,map.closest('.gs-body').parentElement);
  assert.equal(legend.nextElementSibling,v.container.querySelector('.gs-map-status'));
  await act(async()=>map.reportLegend(layer.id,mapLayerKey(layer,{
    ...content,preview_raster_style:{mode:'single',band:1},
  },sample.view.crs),ramp));
  assert.equal(legend.hidden,true);
});


test('switching flushes the last layer style and keeps the draft on a failed write',async t=>{
  const v=await setup(t);
  const projects=Object.fromEntries(['p','q'].map(id=>[id,{...project(id),layers:[{
    id:id+'-layer',name:'样式样本',visible:true,
    resource:{kind:'dataset',id:id+'-data',version:'v'},
    style:{color:'#224466',opacity:.7},
  }]}]));
  const patches=[];
  let rejectWrites=true;
  globalThis.fetch=async(url,options)=>{
    if(url==='/api/geospace/status')return {ok:true,status:200,json:async()=>({state:'ready'})};
    const call=JSON.parse(options.body);
    const id=call.path.split('/')[3], p=projects[id];
    if(call.method==='PATCH'&&call.path.includes('/layers/')){
      patches.push(call);
      if(rejectWrites)return {ok:true,json:async()=>({status:502,error:'写入中断'})};
      p.layers[0].style=call.body.style;p.revision++;
    }
    const data=call.path==='/v1/projects'?{projects:Object.values(projects)}:
      call.path==='/v1/tools'?{tools:[]}:call.path.endsWith('/tasks')?{tasks:[]}:
      call.path.endsWith('/content')?{kind:'vector',descriptor:{geometry_types:['Polygon']}}:structuredClone(p);
    return {ok:true,json:async()=>({data})};
  };
  await v.render(React.createElement(Workbench,{renderAssistant:()=>null}));
  const button=text=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===text);
  const select=v.container.querySelector('[aria-label="选择GIS工程"]');
  const changeProject=async id=>{select.value=id;await v.event(select,new v.window.Event('change',{bubbles:true}));};
  const opacity=()=>v.container.querySelector('[aria-label="矢量不透明度百分比"]');
  await v.click(button('样式'));
  await v.setInput(opacity(),'37');
  await changeProject('q');
  assert.equal(select.value,'p');
  assert.equal(opacity().value,'37');
  assert.ok(button('重试保存样式'));
  assert.equal(patches.length,1);
  rejectWrites=false;
  await changeProject('q');
  assert.equal(select.value,'q');
  assert.equal(patches.length,2);
  assert.ok(patches.every(call=>call.path==='/v1/projects/p/layers/p-layer'));
  await changeProject('p');
  await v.click(button('样式'));
  assert.equal(opacity().value,'37');
  assert.equal(projects.q.layers[0].style.opacity,.7);
});

test('a pending terrain choice cannot be overwritten by switching to 2D, and returns with 3D',async t=>{
  const v=await setup(t), originalFetch=globalThis.fetch, writes=[];
  let p=project('p'),resolve;
  p.view.vertical_exaggeration=3;
  const pending=new Promise(ok=>{resolve=ok;});
  globalThis.fetch=async(url,options)=>{
    const call=options?.body&&JSON.parse(options.body);
    if(call?.method==='PATCH'&&call.path==='/v1/projects/p'){
      writes.push(call.body);
      if(call.body.view.terrain_source==='none'&&writes.length===2)await pending;
      p={...p,revision:p.revision+1,view:call.body.view};
      return {ok:true,json:async()=>({data:p})};
    }
    if(call?.path==='/v1/projects/p')return {ok:true,json:async()=>({data:p})};
    return originalFetch(url,options);
  };
  await v.render(React.createElement(Workbench,{renderAssistant:()=>null}));
  const mode=v.container.querySelector('[aria-label="地图视图"]');
  async function change(control,value){control.value=value;await v.event(control,new v.window.Event('change',{bubbles:true}));}
  await change(mode,'3d');
  const selector=()=>v.container.querySelector('[aria-label="地形高程"]');
  await change(selector(),'none');assert.ok(mode.disabled);assert.ok(selector().disabled);
  await change(mode,'2d');assert.equal(writes.length,2);
  await act(async()=>{resolve();await pending;});
  await change(mode,'2d');assert.equal(selector(),null);assert.equal(writes.at(-1).view.terrain_source,'none');
  await change(mode,'3d');assert.equal(selector().value,'none');
  const factor=()=>v.container.querySelector('[aria-label="要素高程倍率"]');
  const baseInput=()=>v.container.querySelector('[aria-label="基准平面高程"]');
  const clampBox=()=>v.container.querySelector('[aria-label="裁剪基准面以下高程"]');
  assert.equal(factor().value,'3');
  await v.setInput(factor(),'5');assert.equal(writes.at(-1).view.vertical_exaggeration,5);
  await v.setInput(baseInput(),'250');assert.equal(writes.at(-1).view.elevation_base,250);
  await v.click(clampBox());
  assert.equal(writes.at(-1).view.elevation_clamp_base,true);
  await change(mode,'2d');assert.equal(factor(),null);assert.equal(baseInput(),null);
  await change(mode,'3d');assert.equal(factor().value,'5');assert.equal(baseInput().value,'250');assert.equal(clampBox().checked,true);
  await v.setInput(factor(),'1');assert.equal(writes.at(-1).view.vertical_exaggeration,1);
});

test('narrow desktop uses the toolbox bottom sheet through the 560px breakpoint, without an inline divider',async t=>{
  const v=await setup(t,480);
  await v.render(React.createElement(Workbench,{renderAssistant:()=>null,host:'web'}));
  const tools=[...v.container.querySelectorAll('button')].find(el=>el.textContent==='分析工具箱');
  await v.click(tools);
  assert.ok(v.container.querySelector('.gs-left-dock.is-toolbox.gs-layers-overlay'));
  assert.equal(v.container.querySelector('[aria-label="调整图层栏宽度"]'),null);
  await v.click(v.container.querySelector('[aria-label="收起分析工具箱"]'));
  assert.equal(v.container.querySelector('.gs-left-dock.is-toolbox'),null);
});

test('switching to mobile before the GIS service loads preserves only the requested project; active project wins afterwards',async t=>{
  const v=await setup(t,390),original=globalThis.fetch;
  let release;
  const gate=new Promise(resolve=>{release=resolve;});
  globalThis.fetch=async(url,opts)=>{if(url==='/api/geospace/status')await gate;return original(url,opts);};
  const render=()=>v.render(React.createElement(Workbench,{renderAssistant:()=>null,host:'web'}));
  const href=()=>v.container.querySelector('.gs-mobile-hint a').getAttribute('href');
  await render();assert.equal(href(),'/?view=mobile');
  await v.render(null);v.window.history.replaceState({},'', '/?project_id=q&other=private');
  await render();assert.equal(href(),'/?view=mobile&project_id=q');
  await act(async()=>release());
  const select=v.container.querySelector('[aria-label="选择GIS工程"]');
  assert.equal(select.value,'q');
  select.value='p';await v.event(select,new v.window.Event('change',{bubbles:true}));
  assert.equal(href(),'/?view=mobile&project_id=p');
});
