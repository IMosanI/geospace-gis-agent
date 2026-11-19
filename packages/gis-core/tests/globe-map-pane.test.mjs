
import test from "node:test";
import assert from "node:assert/strict";
import {EventEmitter} from "node:events";
import {compileComponent,domHarness,React,act,deferred} from "./helpers/react-dom.mjs";
let instances=[],observers=[];
class MockMap extends EventEmitter{
 constructor(options){super();this.options=options;this.sources=new Map();this.layers=new Map();this.canvas=document.createElement("canvas");this.doubleClickZoom={disable:()=>this.draw=true,enable:()=>this.draw=false};instances.push(this);}
 addControl(control,position){(this.controls||=[]).push(control);this.controlPosition=position;this.options.container.appendChild(control.onAdd(this));} addSource(id,source){this.sources.set(id,{...source,setData(data){this.data=data;}});}
 getSource(id){return this.sources.get(id);}removeSource(id){this.sources.delete(id);}
 addLayer(layer){this.layers.set(layer.id,layer);}getLayer(id){return this.layers.get(id);}removeLayer(id){this.layers.delete(id);}
 setLayoutProperty(id,key,value){this.layers.get(id).layout[key]=value;}setPaintProperty(id,key,value){this.layers.get(id).paint[key]=value;}
 moveLayer(){} getCanvas(){return this.canvas;}getCenter(){return {lng:190,lat:25};}getZoom(){return 4;}getBearing(){return 190;}getPitch(){return 20;}
 queryRenderedFeatures(){return this.hits||[];} fitBounds(bounds){this.fitted=bounds;}
 getContainer(){return this.options.container;}
 resize(){this.resized=true;}remove(){this.removed=true;for(const control of this.controls||[])control.onRemove();this.removeAllListeners();}flyTo(options){this.flown=options;}easeTo(){}
}
class MockNavigation{
 onAdd(){this.element=document.createElement('div');this.element.className='maplibregl-ctrl maplibregl-ctrl-group';for(const name of ['zoom-in','zoom-out','compass']){const button=document.createElement('button');button.className='maplibregl-ctrl-'+name;button.innerHTML='<span class="maplibregl-ctrl-icon"></span>';this.element.appendChild(button);}return this.element;}
 onRemove(){this.element.remove();}
}
class MockScale{
 onAdd(map){this.map=map;this.element=document.createElement("span");this.element.textContent="scale";map.on("move",this.listener=()=>{});return this.element;}
 onRemove(){this.element.remove();this.map.off("move",this.listener);}
}
const plugin={name:"mock-globe-sdk",setup(build){
 build.onResolve({filter:/^(maplibre-gl|geospace-globe-worker)$/},args=>({path:args.path,namespace:"test-globe"}));
 build.onLoad({filter:/.*/,namespace:"test-globe"},args=>({contents:args.path==="geospace-globe-worker"?"export default "+JSON.stringify("worker"):"export const Map=globalThis.__globeSDK.Map, ScaleControl=globalThis.__globeSDK.Scale, NavigationControl=globalThis.__globeSDK.Navigation, setWorkerUrl=()=>{};",loader:"js"}));
}};
globalThis.__globeSDK={Map:MockMap,Scale:MockScale,Navigation:MockNavigation};
const GlobeMapPane=await compileComponent(new URL("../src/workbench/GlobeMapPane.tsx",import.meta.url),"GlobeMapPane",[plugin]);
delete globalThis.__globeSDK;
const layer={id:"layer",name:"Layer",visible:true,resource:{kind:"dataset",id:"data",version:"1"},style:{color:"#ff0000",outline:"#000000",opacity:.5,width:2}};
const geojson={type:"FeatureCollection",features:[]};
async function setup(t){
 const view=await domHarness();instances=[];observers=[];
 const previous=globalThis.ResizeObserver;
 globalThis.ResizeObserver=class{constructor(fn){this.fn=fn;observers.push(this);}observe(){}disconnect(){this.disconnected=true;}};
 t.after(async()=>{await view.cleanup();if(previous===undefined)delete globalThis.ResizeObserver;else globalThis.ResizeObserver=previous;});
 const views=[],identified=[],errors=[],exports=[],scale=document.createElement("div");document.body.appendChild(scale);
 const props={project:{id:"project",layers:[layer],view:{basemap:"blank",center:[105,30],zoom:5,bearing:15,pitch:10}},contents:{layer:{kind:"vector",geojson,descriptor:{bbox:[100,20,110,40]}}},fit:"layer",scaleTarget:scale,onView:(...args)=>views.push(args),onIdentify:value=>identified.push(value),onError:value=>errors.push(value),onRegisterExport:value=>exports.push(value)};
 return {...view,props,views,identified,errors,exports,scale};
}
test("globe waits for style readiness, shares vector resources and drawing, persists canonical camera and releases controls",async t=>{
 const v=await setup(t);await v.render(React.createElement(GlobeMapPane,v.props));const map=instances[0];
 const globeButton=v.container.querySelector('button[aria-label="全球视图"]'),group=globeButton.parentElement;
 assert.equal(map.options.zoom,4);assert.equal(map.sources.size,0);assert.equal(globeButton.disabled,true);
 assert.equal(map.controlPosition,'top-right');assert.equal(group.querySelectorAll('button').length,4);assert.equal(group.querySelectorAll('button[aria-label="正北俯视"]').length,1);assert.equal(group.querySelectorAll('svg').length,4);
 assert.equal(v.scale.textContent,"scale");assert.equal(typeof v.exports.at(-1),"function");
 await act(async()=>{map.emit("style.load");await Promise.resolve();});
 assert.equal(globeButton.disabled,false);globeButton.click();assert.equal(map.flown.bearing,0);assert.equal(map.flown.pitch,0);assert.ok(map.flown.zoom>=-1&&map.flown.zoom<=3);
 assert.equal([...map.sources.values()].find(s=>s.type==="geojson"&&s.data===geojson)?.data,geojson);
 assert.deepEqual(map.fitted,[[100,20],[110,40]]);
 const sourceId=[...map.sources.keys()].find(id=>!['gs-draft','gs-selection'].includes(id)),originalSource=map.getSource(sourceId);
 assert.equal(originalSource.generateId,true);
 await v.render(React.createElement(GlobeMapPane,{...v.props,project:{...v.props.project,view:{...v.props.project.view,center:[106,31],zoom:6}},contents:{...v.props.contents}}));
 assert.equal(instances.length,1);assert.equal(map.getSource(sourceId),originalSource);
 const draft={type:"FeatureCollection",features:[{type:"Feature",geometry:{type:"Point",coordinates:[105,30]},properties:{}}]},points=[];
 await v.render(React.createElement(GlobeMapPane,{...v.props,draft,onDrawPoint:p=>points.push(p)}));
 assert.equal(instances.length,1);assert.equal(map.getSource("gs-draft").data,draft);assert.equal(map.draw,true);
 map.emit("click",{lngLat:{lng:190,lat:25},point:{x:1,y:2}});assert.deepEqual(points,[[-170,25]]);
 await v.render(React.createElement(GlobeMapPane,v.props));map.emit("moveend");
 assert.deepEqual(v.views.at(-1),[[-170,25],5,{bearing:-170,pitch:20}]);
 map.hits=[{id:0,layer:{id:sourceId+'-point'}}];
 map.emit("click",{lngLat:{lng:190,lat:25},point:{x:1,y:2}});assert.equal(v.identified[0].__gsFeatureSelection,true);
 map.hits=[];
 map.emit("click",{lngLat:{lng:190,lat:25},point:{x:1,y:2}});assert.equal(v.identified[1],null);
 await v.render(React.createElement(GlobeMapPane,{...v.props,project:{...v.props.project,layers:[]}}));
 assert.equal(map.getSource(sourceId),undefined);assert.deepEqual([...map.sources.keys()],["gs-selection","gs-draft"]);
 await v.render(null);assert.equal(map.removed,true);assert.equal(map.listenerCount("move"),0);assert.equal(v.scale.textContent,"");assert.equal(v.exports.at(-1),null);assert.equal(observers[0].disconnected,true);assert.deepEqual(v.errors,[]);
});
test("unmount cancels pending raster requests and export readiness; late style callbacks cannot reattach",async t=>{
 const v=await setup(t),pending=deferred();let signal;
 globalThis.fetch=async(_url,options)=>{signal=options.signal;await pending.promise;return {ok:true,json:async()=>({encoding:"base64",data:"eA==",media_type:"image/png"})};};
 const props={...v.props,project:{...v.props.project,layers:[{...layer,resource:{kind:"raster",id:"raster",version:"1"}}]},contents:{layer:{kind:"raster",preview_url:"/preview",bounds:[100,20,110,40]}}};
 await v.render(React.createElement(GlobeMapPane,props));const map=instances[0],style=map.listeners("style.load")[0],exportPending=v.exports.at(-1)();const rejected=assert.rejects(exportPending,/关闭|切换/);
 await act(async()=>{map.emit("style.load");await Promise.resolve();});assert.ok(signal);assert.equal(signal.aborted,false);
 await v.render(null);assert.equal(signal.aborted,true);await rejected;
 await act(async()=>{pending.resolve();await pending.promise;style();await Promise.resolve();});
 assert.equal(map.sources.size,2);assert.deepEqual(v.errors,[]);
});
