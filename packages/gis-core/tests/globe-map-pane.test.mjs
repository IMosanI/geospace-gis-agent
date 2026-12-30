
import test from "node:test";
import assert from "node:assert/strict";
import {EventEmitter} from "node:events";
import {compileComponent,domHarness,React,act,deferred} from "./helpers/react-dom.mjs";
let instances=[],observers=[];
class MockMap extends EventEmitter{
 constructor(options){super();this.options=options;this.sources=new Map();this.layers=new Map();this.featureStates=new Map();this.canvas=document.createElement("canvas");this.doubleClickZoom={disable:()=>this.draw=true,enable:()=>this.draw=false};instances.push(this);}
 addControl(control,position){(this.controls||=[]).push(control);this.controlPosition=position;this.options.container.appendChild(control.onAdd(this));} addSource(id,source){this.sources.set(id,{...source,setData(data){this.data=data;}});}
 setTerrain(value){this.terrain=value;(this.terrainWrites||=[]).push(value);} triggerRepaint(){this.repainted=true;}
 getSource(id){return this.sources.get(id);}removeSource(id){this.sources.delete(id);}
 addLayer(layer){if(layer.type!=='custom'){layer.layout=layer.layout||{};layer.paint=layer.paint||{};}this.layers.set(layer.id,layer);}getLayer(id){return this.layers.get(id);}removeLayer(id){this.layers.delete(id);}
 setLayoutProperty(id,key,value){this.layers.get(id).layout[key]=value;}setPaintProperty(id,key,value){this.layers.get(id).paint[key]=value;}
 setFilter(id,filter){this.layers.get(id).filter=filter;}
 setFeatureState(target,state){this.featureStates.set(target.source+':'+target.id,{...(this.featureStates.get(target.source+':'+target.id)||{}),...state});}
 queryTerrainElevation(lngLat){return this.terrain&&this.mockElevation!=null?this.mockElevation*(this.terrain.exaggeration??1):null;}
 moveLayer(){} getCanvas(){return this.canvas;}getCenter(){return {lng:190,lat:25};}getZoom(){return 4;}getBearing(){return 190;}getPitch(){return 20;}
 queryRenderedFeatures(){return this.hits||[];} fitBounds(bounds){this.fitted=bounds;}
 getContainer(){return this.options.container;}
 resize(eventData){this.resized=true;(this.resizeEvents||=[]).push(eventData);this.emit('moveend',eventData);}redraw(){this.redrawn=(this.redrawn||0)+1;}remove(){this.removed=true;for(const control of this.controls||[])control.onRemove();this.removeAllListeners();}flyTo(options){this.flown=options;}easeTo(){}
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
 build.onLoad({filter:/.*/,namespace:"test-globe"},args=>({contents:args.path==="geospace-globe-worker"?"export default "+JSON.stringify("worker"):"export const Map=globalThis.__globeSDK.Map, ScaleControl=globalThis.__globeSDK.Scale, NavigationControl=globalThis.__globeSDK.Navigation, addProtocol=()=>{}, removeProtocol=()=>{}, setWorkerUrl=()=>{};",loader:"js"}));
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
 await v.render(React.createElement(GlobeMapPane,v.props));await act(async()=>{map.emit("moveend");});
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
test('unified Z exaggeration, base plane, extrusion and cursor elevation update cleanly',async t=>{
 const v=await setup(t),pending=deferred();
 globalThis.fetch=async()=>{await pending.promise;return {ok:true,json:async()=>({encoding:'base64',data:'eA==',media_type:'image/png'})};};
 const dem={...layer,id:'hill',name:'DEM',resource:{kind:'raster',id:'dem-a',version:'1'}};
 const polyLayer={...layer,id:'poly',name:'Buildings',style:{...layer.style,extrusion:{enabled:true,mode:'upward',height_mode:'constant',height:40,base_mode:'constant',base:10,use_scene_base:false,vertical_gradient:true}}};
 const collection={type:'FeatureCollection',features:[{type:'Feature',properties:{},geometry:{type:'Point',coordinates:[105,30,150]}}]};
 const polyCollection={type:'FeatureCollection',features:[{type:'Feature',properties:{},geometry:{type:'Polygon',coordinates:[[[105,30],[105.01,30],[105.01,30.01],[105,30.01],[105,30]]]}}]};
 const contents={...v.props.contents,layer:{...v.props.contents.layer,geojson:collection},poly:{...v.props.contents.layer,geojson:polyCollection},hill:{kind:'raster',preview_url:'/preview',bounds:[104,29,106,31],descriptor:{id:'dem-a',count:1,width:256,bounds:[104,29,106,31]}}};
 const coords=[];
 const render=(terrain,picked=[],factor=3,base=0,clamp=false,activePoly=polyLayer)=>v.render(React.createElement(GlobeMapPane,{...v.props,onCoordinates:c=>coords.push(c),selection:picked,contents,project:{...v.props.project,layers:[layer,activePoly,dem],view:{...v.props.project.view,terrain_source:terrain,vertical_exaggeration:factor,elevation_base:base,elevation_clamp_base:clamp}}}));
 await render('auto');const map=instances[0];
 await act(async()=>{map.emit('style.load');await Promise.resolve();});
 assert.deepEqual(map.terrain,{source:'gs-terrain',exaggeration:3});
 await v.click(v.container.querySelector('.gs-scene-toggle'));
 map.easeTo=opts=>{map.pose=opts;};
 await v.click([...v.container.querySelectorAll('.gs-camera-row button')].find(b=>b.textContent==='低视角'));
 assert.equal(map.pose.pitch,70);
 await v.click(v.container.querySelector('.gs-scene input[type=checkbox]'));
 assert.equal(map.getLayer('gs-shade').type,'hillshade');
 assert.equal(map.getSource('gs-shade-source').type,'raster-dem');
 assert.match(map.getSource('gs-terrain').tiles[0],/dem-a\/\{z\}\/\{x\}\/\{y\}\.png$/);
 const elevated=[...map.layers.values()].find(l=>l.renderingMode==='3d');
 assert.equal(elevated.exaggeration,3);
 const extLayers=[...map.layers.values()].filter(l=>l.type==='fill-extrusion');
 assert.equal(extLayers.length,2);
 const extLayer=extLayers.find(l=>l.layout.visibility==='visible');
 assert.ok(extLayer);
 assert.equal(extLayers.find(l=>l!==extLayer).layout.visibility,'none');
 assert.deepEqual(extLayer.paint['fill-extrusion-height'],['*',['+',['max',0,10],['max',0,40]],3]);

 // Updating vertical_exaggeration updates BOTH terrain.exaggeration and elevated/extrusion without recreating gs-terrain.
 const tiles=map.getSource('gs-terrain');
 await render('auto',[],5);
 assert.equal(map.getSource('gs-terrain'),tiles);
 assert.deepEqual(map.terrain,{source:'gs-terrain',exaggeration:5});
 assert.equal(elevated.exaggeration,5);
 assert.deepEqual(extLayer.paint['fill-extrusion-height'],['*',['+',['max',0,10],['max',0,40]],5]);
 assert.ok(map.repainted);

 // Cursor elevation readout divides out terrain exaggeration and adds scene base.
 map.mockElevation=120;
 await render('auto',[],2,300,true);
 assert.match(map.getSource('gs-terrain').tiles[0],/\?base=300&clamp=1$/);
 map.emit('mousemove',{lngLat:{lng:105,lat:30}});
 assert.match(coords.at(-1),/高程 420\.0 m$/);

 // Disabling terrain switches off DEM, and selecting extruded vs 3D Z features updates states.
 await render('none',[{layerId:'layer',index:0},{layerId:'poly',index:0}]);
 assert.equal(map.terrain,null);assert.equal(map.getSource('gs-terrain'),undefined);
 assert.equal(map.getSource('gs-shade-source'),undefined);
 assert.equal(map.getLayer('gs-shade'),undefined);
 assert.deepEqual([...elevated.selected],[0]);
 assert.equal(map.getSource('gs-selection').data.features.filter(f=>f.geometry).length,0);
 assert.equal([...map.featureStates.values()].some(s=>s.selected===true),true);
 await v.render(null);pending.resolve();assert.ok(map.removed);assert.deepEqual(v.errors,[]);
});

test('container resize deduplicates size, redraws synchronously, and ignores resize-induced moveend',async t=>{
 const v=await setup(t);
 await v.render(React.createElement(GlobeMapPane,v.props));
 const map=instances[0],obs=observers[0];
 await act(async()=>{map.emit('style.load');await Promise.resolve();});
 const el=v.container.querySelector('.gs-globe');
 let w=800,h=500;
 Object.defineProperty(el,'clientWidth',{configurable:true,get:()=>w});
 Object.defineProperty(el,'clientHeight',{configurable:true,get:()=>h});
 const viewCountBefore=v.views.length;
 obs.fn();
 assert.equal(map.resizeEvents?.length||0,1);
 assert.equal(map.redrawn,1);
 assert.equal(v.views.length,viewCountBefore);
 // Duplicate same-size or zero-size notifications are ignored.
 obs.fn();
 w=0;obs.fn();
 assert.equal(map.resizeEvents.length,1);
 assert.equal(map.redrawn,1);
 // Real container resize repaints synchronously without triggering view persistence.
 w=800;h=320;obs.fn();
 assert.equal(map.resizeEvents.length,2);
 assert.equal(map.redrawn,2);
 assert.equal(v.views.length,viewCountBefore);
 // Explicit camera moveend still persists view normally.
 await act(async()=>{map.emit('moveend');});
 assert.equal(v.views.length,viewCountBefore+1);
 await v.render(null);
});
