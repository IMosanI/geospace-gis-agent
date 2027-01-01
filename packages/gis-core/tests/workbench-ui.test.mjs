import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {build} from 'esbuild';
import {JSDOM} from 'jsdom';
import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import View from 'ol/View.js';
import Observable from 'ol/Observable.js';
import {createNorthControl} from '../src/workbench/planarNavigation.mjs';
import {navigationIcons} from '../src/workbench/navigationIcons.mjs';
import Zoom from 'ol/control/Zoom.js';
import {createToolCatalog,groupToolCatalog,filterToolCatalog,catalogKey,toolFormSchema,resolveCatalogTool} from '../src/workbench/toolCatalog.mjs';
import {validateForm,formKind,resolveInput,parseNumberList} from '../src/workbench/toolForm.mjs';

const tools=JSON.parse(await readFile(new URL('./fixtures/registered-tools.json',import.meta.url),'utf8')).tools;
const entries=createToolCatalog(tools);

test('all registered tools remain discoverable, with distinct runnable preset keys and a fallback for future tools',()=>{
  assert.equal(tools.length,99);
  assert.equal(entries.length,104);
  assert.equal(new Set(entries.map(catalogKey)).size,104);
  assert.deepEqual(new Set(entries.map(tool=>tool.id)),new Set(tools.map(tool=>tool.id)));
  const buffer=entries.find(tool=>tool.id==='vector.buffer');
  assert.deepEqual(buffer.catalog.path,['分析工具','邻近分析']);
  const groups=groupToolCatalog(entries);
  assert.equal(groups.length,7);
  assert.equal(groups.reduce((sum,box)=>sum+box.count,0),104);
  const imagery=groups.find(group=>group.id==='imagery');
  assert.equal(imagery.count,13);
  assert.deepEqual(new Set(imagery.sets.map(set=>set.name)),new Set(['光谱指数','波段处理','影像变换','影像分类','影像增强','分类后处理','变化检测']));
  const future=createToolCatalog([{id:'future.operation',name:'Future',description:'New',input_schema:{}}]);
  assert.equal(future[0].catalog.boxId,'extensions');
  assert.equal(future[0].catalog.set,'其他工具');
});

test('category search and server search retain specific index presets instead of returning every sibling',()=>{
  assert.deepEqual(filterToolCatalog(entries,'NDWI',['raster.index']).map(tool=>tool.catalog.defaults.index),['NDWI','MNDWI']);
  assert.deepEqual(filterToolCatalog(entries,'MNDWI',['raster.index']).map(tool=>tool.catalog.defaults.index),['MNDWI']);
  assert.deepEqual(new Set(filterToolCatalog(entries,'邻近分析').map(tool=>tool.id)),new Set(['vector.buffer','vector.near','vector.generate_near_table','vector.polygon_neighbors','vector.multiple_ring_buffer','vector.voronoi']));
  assert.ok(filterToolCatalog(entries,'Spatial Analyst').some(tool=>tool.id==='terrain.slope'));
  assert.deepEqual(filterToolCatalog(entries,'unknown task',['vector.buffer']).map(tool=>tool.id),['vector.buffer']);
});

test('query shortcuts require the corresponding filter and keep the underlying service schema intact',()=>{
  const source={kind:'dataset',id:'test'};
  const attributes=entries.find(tool=>catalogKey(tool)==='vector.query::attributes');
  const extent=entries.find(tool=>catalogKey(tool)==='vector.query::extent');
  assert.match(validateForm(toolFormSchema(attributes),{source},attributes.id),/field/);
  assert.match(validateForm(toolFormSchema(extent),{source},extent.id),/bbox/);
  assert.equal(validateForm(toolFormSchema(attributes),{source,field:'population',operator:'gt',value:10},attributes.id,[{name:'population',type:'number'}]),'');
  assert.equal(validateForm(toolFormSchema(extent),{source,bbox:[110,20,111,21]},extent.id),'');
  assert.ok(!attributes.input_schema.required?.includes('field'));
  assert.ok(!extent.input_schema.required?.includes('bbox'));
});

test('open preset windows survive catalog refreshes and close only when their actual tool is disabled',()=>{
  assert.equal(resolveCatalogTool(createToolCatalog(tools),'raster.index::ndwi',tools).catalog.defaults.index,'NDWI');
  assert.equal(resolveCatalogTool(entries,'raster.index',tools).id,'raster.index');
  const disabled=tools.filter(tool=>tool.id!=='raster.index');
  assert.equal(resolveCatalogTool(createToolCatalog(disabled),'raster.index::ndwi',disabled),undefined);
});

test('north control resets actual OpenLayers rotation while preserving center and resolution',()=>{
  const dom=new JSDOM('<body></body>');globalThis.document=dom.window.document;
  const view=new View({center:[1200,3400],resolution:25,rotation:1.2});
  const zoom=new Zoom();document.body.append(zoom.element);
  const control=createNorthControl({duration:0,target:zoom.element}),map=new Observable();
  map.getView=()=>view;map.getOverlayContainerStopEvent=()=>document.body;map.render=()=>{};
  control.setMap(map);
  assert.ok(!control.element.classList.contains('ol-hidden'));
  control.element.querySelector('button').click();
  assert.equal(view.getRotation(),0);
  assert.deepEqual(view.getCenter(),[1200,3400]);
  assert.equal(view.getResolution(),25);
  assert.equal(control.element.querySelector('button').getAttribute('aria-label'),'二维地图回正');
  assert.equal(zoom.element.lastElementChild,control.element);
  assert.equal(control.element.querySelector('svg').outerHTML,new JSDOM(navigationIcons.compass).window.document.querySelector('svg').outerHTML);
  assert.equal(zoom.element.querySelectorAll('button').length,3);
  control.setMap(null);dom.window.close();delete globalThis.document;
});

test('new analysis forms accept numeric lists, reject invalid rules and keep all tools categorized',()=>{
  const schema=id=>tools.find(tool=>tool.id===id).input_schema;
  const source={kind:'dataset',id:'a'},raster={kind:'raster',id:'r'};
  assert.equal(formKind('breaks',resolveInput(schema('raster.reclassify'),schema('raster.reclassify').properties.breaks),'raster.reclassify'),'numbers');
  assert.deepEqual(parseNumberList('0, .5, 1e2').value,[0,.5,100]);
  assert.ok(parseNumberList('1, nope').error);
  assert.equal(validateForm(schema('raster.reclassify'),{source:raster,breaks:[0,.5,1],new_values:[1,2]},'raster.reclassify'),'');
  assert.match(validateForm(schema('raster.reclassify'),{source:raster,breaks:[1,0],new_values:[1]},'raster.reclassify'),/严格递增/);
  assert.match(validateForm(schema('vector.multiple_ring_buffer'),{source,distances:[10,5]},'vector.multiple_ring_buffer'),/严格递增/);
  assert.match(validateForm(schema('raster.focal'),{source:raster,window_size:4},'raster.focal'),/奇数/);
  assert.ok(entries.every(tool=>tool.catalog.set!=='其他工具'));
  assert.deepEqual(entries.find(tool=>tool.id==='raster.zonal').catalog.path,['空间分析工具','分区分析']);
});

async function loadComponent(path){
  const result=await build({entryPoints:[new URL(path,import.meta.url).pathname],bundle:true,write:false,format:'cjs',platform:'node',jsx:'automatic',external:['react','react/jsx-runtime'],loader:{'.css':'text'}});
  const module={exports:{}};
  new Function('require','module','exports',result.outputFiles[0].text)(createRequire(import.meta.url),module,module.exports);
  return module.exports;
}

test('toolbox folders expand, collapse and reveal matching search results without losing their hierarchy',async()=>{
  const dom=new JSDOM('<body><div id="mount"></div></body>',{pretendToBeVisual:true});
  globalThis.window=dom.window;globalThis.document=dom.window.document;globalThis.IS_REACT_ACT_ENVIRONMENT=true;
  const {ToolCatalogTree}=await loadComponent('../src/workbench/ToolCatalogTree.tsx');
  const root=createRoot(document.querySelector('#mount'));
  const settle=()=>new Promise(resolve=>setTimeout(resolve,10));
  try{
    await act(async()=>{root.render(React.createElement(ToolCatalogTree,{entries,onRun(){}}));await settle();});
    assert.deepEqual([...document.querySelectorAll('.gs-catalog-box[open]>summary strong')].map(node=>node.textContent),['分析工具','空间分析工具','遥感影像处理']);
    await act(async()=>{[...document.querySelectorAll('button')].find(button=>button.textContent==='全部折叠').click();await settle();});
    assert.ok([...document.querySelectorAll('details')].every(folder=>!folder.open));
    await act(async()=>{[...document.querySelectorAll('button')].find(button=>button.textContent==='全部展开').click();await settle();});
    assert.ok([...document.querySelectorAll('details')].every(folder=>folder.open));
    await act(async()=>{root.render(React.createElement(ToolCatalogTree,{entries:filterToolCatalog(entries,'NDWI'),searching:true,onRun(){}}));await settle();});
    assert.ok([...document.querySelectorAll('details')].every(folder=>folder.open));
    assert.deepEqual([...document.querySelectorAll('.gs-catalog-tool strong')].map(node=>node.textContent),['NDWI 水体指数','MNDWI 改进水体指数']);
    await act(async()=>{root.render(React.createElement(ToolCatalogTree,{entries:filterToolCatalog(entries,'MNDWI'),searching:true,onRun(){}}));await settle();});
    assert.deepEqual([...document.querySelectorAll('.gs-catalog-tool strong')].map(node=>node.textContent),['MNDWI 改进水体指数']);
  }finally{await act(async()=>root.unmount());dom.window.close();delete globalThis.window;delete globalThis.document;delete globalThis.IS_REACT_ACT_ENVIRONMENT;}
});

test('floating windows cross map and sidebar boundaries, clamp to the full workbench and release capture',async()=>{
  const dom=new JSDOM('<body><main class="gs-workbench"><div class="gs-center"></div><div class="gs-window-layer"><div id="mount"></div></div></main></body>',{pretendToBeVisual:true});
  globalThis.window=dom.window;globalThis.document=dom.window.document;globalThis.IS_REACT_ACT_ENVIRONMENT=true;
  const {useFloatingWindow}=await loadComponent('../src/workbench/useFloatingWindow.tsx');
  const layer=document.querySelector('.gs-window-layer');let area={left:20,top:50,right:1220,bottom:850,width:1200,height:800};
  layer.getBoundingClientRect=()=>area;
  Object.defineProperties(layer,{clientWidth:{get:()=>area.width},clientHeight:{get:()=>area.height}});
  let header,element,captured=false;
  function Window(){const ref=React.useRef(null),props=useFloatingWindow(ref);return React.createElement('section',{ref,className:'gs-tool',style:{position:'absolute',left:400,top:160}},React.createElement('header',props,'Move me'));}
  const original=dom.window.HTMLElement.prototype.getBoundingClientRect;
  dom.window.HTMLElement.prototype.getBoundingClientRect=function(){if(this.classList.contains('gs-tool')){const left=area.left+parseFloat(this.style.left||'400'),top=area.top+parseFloat(this.style.top||'160'),width=Math.min(380,parseFloat(this.style.maxWidth||'380')),height=Math.min(320,parseFloat(this.style.maxHeight||'320'));return {left,top,right:left+width,bottom:top+height,width,height};}return original.call(this);};
  Object.defineProperty(dom.window.HTMLElement.prototype,'offsetParent',{configurable:true,get(){return this.classList.contains('gs-tool')?layer:null;}});
  const root=createRoot(document.querySelector('#mount'));
  try{
    await act(async()=>{root.render(React.createElement(Window));await new Promise(resolve=>window.requestAnimationFrame(resolve));});
    element=document.querySelector('section');header=element.querySelector('header');
    header.setPointerCapture=()=>{captured=true;};header.hasPointerCapture=()=>captured;header.releasePointerCapture=()=>{captured=false;};
    const pointer=(type,x,y)=>{const event=new dom.window.MouseEvent(type,{bubbles:true,button:0,clientX:x,clientY:y});Object.defineProperty(event,'pointerId',{value:1});header.dispatchEvent(event);};
    await act(async()=>{pointer('pointerdown',450,230);pointer('pointermove',110,100);pointer('pointerup',110,100);});
    assert.equal(element.style.left,'60px');assert.equal(element.style.top,'30px');assert.equal(captured,false);
    await act(async()=>{for(let i=0;i<10;i++)header.dispatchEvent(new dom.window.KeyboardEvent('keydown',{bubbles:true,key:'ArrowLeft',shiftKey:true}));});
    assert.equal(element.style.left,'0px');
    await act(async()=>{pointer('pointerdown',30,90);pointer('pointermove',1600,1200);pointer('pointerup',1600,1200);});
    assert.equal(element.style.left,'820px');assert.equal(element.style.top,'480px');
    area={left:20,top:50,right:620,bottom:500,width:600,height:450};
    await act(async()=>{window.dispatchEvent(new dom.window.Event('resize'));});
    assert.equal(element.style.left,'220px');assert.equal(element.style.top,'130px');
    assert.equal(element.style.maxWidth,'600px');
    await act(async()=>{pointer('pointerdown',260,200);window.dispatchEvent(new dom.window.Event('blur'));});
    assert.equal(captured,false);
  }finally{await act(async()=>root.unmount());dom.window.close();delete globalThis.window;delete globalThis.document;delete globalThis.IS_REACT_ACT_ENVIRONMENT;}
});
