import test from 'node:test';
import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
import {compileComponent,domHarness,React,act} from './helpers/react-dom.mjs';
const mapAdapter={name:'map-surface',setup(build){build.onResolve({filter:/^ol\/Map.js$/},()=>({path:'map-surface',namespace:'map-surface'}));build.onLoad({filter:/.*/,namespace:'map-surface'},()=>({resolveDir:fileURLToPath(new URL('..',import.meta.url)),contents:`
import Collection from 'ol/Collection.js';
export default class MapSurface {
 constructor(options){this.target=options.target;this.layers=new Collection(options.layers);this.interactions=[];this.handlers={};this.view=options.view;this.viewport=document.createElement('div');options.target.append(this.viewport);globalThis.__featureMap=this;}
 getTargetElement(){return this.target} getView(){return this.view} getViewport(){return this.viewport} getLayers(){return this.layers}
 on(name,fn){this.handlers[name]=fn} addLayer(layer){this.layers.push(layer)} removeLayer(layer){this.layers.remove(layer)}
 addInteraction(value){this.interactions.push(value)} removeInteraction(value){this.interactions=this.interactions.filter(v=>v!==value)}
 getEventPixel(event){return [event.clientX,event.clientY]} forEachFeatureAtPixel(pixel,fn){for(const pair of this.hits||[]){const result=fn(...pair);if(result)return result;}}
 setTarget(){} dispose(){} updateSize(){}
}` }));}};
const Pane=await compileComponent(new URL('../src/workbench/PlanarMapPane.tsx',import.meta.url),'PlanarMapPane',[mapAdapter]);
function props(){const features=[{type:'Feature',id:'duplicate',properties:{name:'first'},geometry:{type:'Point',coordinates:[114,26]}},{type:'Feature',id:'duplicate',properties:{name:'second'},geometry:{type:'Point',coordinates:[114.01,26]}}];return {project:{id:'p',view:{crs:'EPSG:3857',center:[114,26],zoom:12,basemap:'blank'},layers:[{id:'layer',visible:true,resource:{kind:'dataset',id:'r',version:'v'},style:{opacity:1,color:'#ff0000',outline:'#000000',width:1}}]},contents:{layer:{kind:'vector',geojson:{type:'FeatureCollection',features}}},fit:null,onView(){},onIdentify(){},onError(error){throw new Error(error);}};}
async function setup(t){const v=await domHarness();t.after(()=>v.cleanup());const old=globalThis.ResizeObserver,controller=globalThis.AbortController;globalThis.AbortController=v.window.AbortController;globalThis.ResizeObserver=class{observe(){}disconnect(){}};t.after(()=>{globalThis.ResizeObserver=old;globalThis.AbortController=controller;delete globalThis.__featureMap;});return v;}

test('map picks original index with duplicate IDs and exposes right-click hit identity',async t=>{
 const v=await setup(t),p=props(),selected=[],contexts=[];await v.render(React.createElement(Pane,{...p,onSelectFeatures:(...args)=>selected.push(args),onMapContext:value=>contexts.push(value)}));
 const map=globalThis.__featureMap,layer=map.layers.getArray().find(l=>l.get('gisLayerId')==='layer'),features=layer.getSource().getFeatures();assert.equal(features.length,2);
 map.hits=[[features.find(f=>f.get('__gsIndex')===1),layer]];
 await act(()=>map.handlers.singleclick({coordinate:[0,0],pixel:[1,1],originalEvent:{shiftKey:true}}));assert.deepEqual(selected,[[[{layerId:'layer',index:1}],true]]);
 await v.event(map.viewport,new v.window.MouseEvent('contextmenu',{bubbles:true,clientX:20,clientY:30,cancelable:true}));assert.deepEqual(contexts[0],{x:20,y:30,hits:[{layerId:'layer',index:1}]});
});
test('map geometry edits serialize WGS84 without mutating original features and skip staged deletions',async t=>{
 const v=await setup(t),p=props(),original=JSON.stringify(p.contents),edits=[];
 await v.render(React.createElement(Pane,{...p,selection:[{layerId:'layer',index:0}],featureEdit:true,onGeometryEdit:value=>edits.push(value)}));
 const map=globalThis.__featureMap,modify=map.interactions.find(i=>i.constructor.name==='Modify'),overlay=map.layers.getArray().find(l=>l.getZIndex()===999999),feature=overlay.getSource().getFeatures()[0];assert.ok(modify);
 feature.getGeometry().setCoordinates([0,0]);await act(()=>modify.dispatchEvent({type:'modifyend',features:{getArray:()=>[feature]}}));assert.deepEqual(edits[0],[{layerId:'layer',index:0,geometry:{type:'Point',coordinates:[0,0]}}]);assert.equal(JSON.stringify(p.contents),original);
 await v.render(React.createElement(Pane,{...p,selection:[{layerId:'layer',index:0}],featureEdit:true,editedFeatures:{'layer:0':null}}));assert.equal(overlay.getSource().getFeatures().length,0);
});
test('box selection uses active visible layer and intersects actual geometries',async t=>{
 const v=await setup(t),p=props(),selected=[];await v.render(React.createElement(Pane,{...p,selectionMode:'box',activeLayerId:'layer',onSelectFeatures:(...args)=>selected.push(args)}));
 const map=globalThis.__featureMap,box=map.interactions.find(i=>i.constructor.name==='DragBox'),layer=map.layers.getArray().find(l=>l.get('gisLayerId')==='layer'),feature=layer.getSource().getFeatures().find(f=>f.get('__gsIndex')===0),extent=feature.getGeometry().getExtent();
 box.getGeometry=()=>({getExtent:()=>[extent[0]-1,extent[1]-1,extent[2]+1,extent[3]+1]});await act(()=>box.dispatchEvent({type:'boxend',mapBrowserEvent:{originalEvent:{shiftKey:false}}}));assert.deepEqual(selected,[[[{layerId:'layer',index:0}],false]]);
});
