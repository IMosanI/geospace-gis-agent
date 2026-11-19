import React,{useEffect,useRef} from 'react';
import Collection from 'ol/Collection.js';
import Modify from 'ol/interaction/Modify.js';
import DragBox from 'ol/interaction/DragBox.js';
import OlMap from 'ol/Map.js';
import View from 'ol/View.js';
import GeoJSON from 'ol/format/GeoJSON.js';
import VectorLayer from 'ol/layer/Vector.js';
import ImageLayer from 'ol/layer/Image.js';
import TileLayer from 'ol/layer/Tile.js';
import VectorSource from 'ol/source/Vector.js';
import ImageStatic from 'ol/source/ImageStatic.js';
import ImageCanvasSource from 'ol/source/ImageCanvas.js';
import OSM from 'ol/source/OSM.js';
import XYZ from 'ol/source/XYZ.js';
import Style from 'ol/style/Style.js';
import Stroke from 'ol/style/Stroke.js';
import Fill from 'ol/style/Fill.js';
import CircleStyle from 'ol/style/Circle.js';
import {defaults as controls} from 'ol/control/defaults.js';
import ScaleLine from 'ol/control/ScaleLine.js';
import Zoom from 'ol/control/Zoom.js';
import {createNorthControl} from './planarNavigation.mjs';
import {transformExtent} from 'ol/proj.js';
import {createEmpty,extend,isEmpty} from 'ol/extent.js';
import {getPointResolution} from 'ol/proj.js';
import {get as getProjection} from 'ol/proj.js';
import type {Content,Project} from './api';
import {api} from './api';
import {MapSyncGate,createFitController} from './mapState.mjs';
import {registerProjection,displayCenter,geographicCenter,normalizeProjectedCoordinate,coordinateInformation} from './mapProjection.mjs';
import {rasterWorldCopies} from './wrapRaster.mjs';
import {openLayersPng} from './openLayersExport.mjs';
import {StableMapLayers,mapLayerKey} from './stableMapLayers.mjs';
import {prepareRasterImage} from './prepareRasterImage.mjs';
import {vectorOlStyle} from './vectorOlStyle.mjs';
import {wmsTileTemplate,wmsAttribution} from './wmsTiles.mjs';

import type {MapPaneProps as Props} from './MapPaneProps';
export function PlanarMapPane(props:Props){
 const element=useRef<HTMLDivElement>(null),map=useRef<OlMap|null>(null),current=useRef(props);current.current=props;
 const scope=useRef<any>(null),stable=useRef<any>(null),scale=useRef<ScaleLine|null>(null),locator=useRef(createFitController()),locatorProject=useRef(props.project.id),draftLayer=useRef<VectorLayer<any>|null>(null);
 const format=useRef(new GeoJSON());
 const selectedLayer=useRef<VectorLayer<any>|null>(null),modifier=useRef<Modify|null>(null);
 function syncSelection(){
  const instance=map.current,layer=selectedLayer.current;if(!instance||!layer)return;
  if(modifier.current){instance.removeInteraction(modifier.current);modifier.current.dispose();modifier.current=null;}
  const source=layer.getSource()!;source.clear();
  for(const hit of current.current.selection||[]){
   const key=hit.layerId+':'+hit.index,edits=current.current.editedFeatures||{},original=Object.hasOwn(edits,key)?edits[key]:current.current.contents[hit.layerId]?.geojson?.features?.[hit.index];
   const item=current.current.project.layers.find(l=>l.id===hit.layerId);if(!original||!item?.visible)continue;
   const feature=features(original)[0];if(!feature?.getGeometry())continue;feature.setId(key);feature.set('__gsLayer',hit.layerId);feature.set('__gsIndex',hit.index);source.addFeature(feature);
  }
  if(current.current.featureEdit){
   const modify=new Modify({features:new Collection(source.getFeatures())});modifier.current=modify;
   modify.on('modifyend',event=>current.current.onGeometryEdit?.(event.features.getArray().map(feature=>({layerId:feature.get('__gsLayer'),index:feature.get('__gsIndex'),geometry:format.current.writeGeometryObject(feature.getGeometry()!,{dataProjection:'EPSG:4326',featureProjection:instance.getView().getProjection()})}))));
   instance.addInteraction(modify);
  }
 }
 function fitCurrent(){const p=current.current;if(p.visible===false)return;const bounds=p.fit?p.contents[p.fit]?.descriptor?.bbox||p.contents[p.fit]?.bounds:null;locator.current.fit(p.fit,bounds,Boolean(map.current),(value:number[])=>{const instance=map.current!;const fitBounds=p.contents[p.fit!]?.kind==='wms'?[value[0],Math.max(-85,value[1]),value[2],Math.min(85,value[3])]:value;const extent=transformExtent(fitBounds,'EPSG:4326',instance.getView().getProjection(),16);if(extent.every(Number.isFinite))instance.getView().fit(extent,{padding:[45,45,45,45],maxZoom:16,duration:300});});}
 function features(geojson:any){return format.current.readFeatures(geojson,{dataProjection:'EPSG:4326',featureProjection:map.current!.getView().getProjection()});}
 function syncDraft(){if(!map.current||!draftLayer.current)return;const source=draftLayer.current.getSource();source?.clear();if(current.current.draft)source?.addFeatures(features(current.current.draft));}
 async function createLayer(item:any,content:Content,signal:AbortSignal){
  if(content.kind==='wms'){
   const url=wmsTileTemplate(current.current.project.id,item.id,item.resource.version,item.style.wms?.style||'',content.connection_revision||1);
   const source=new XYZ({url,projection:'EPSG:3857',maxZoom:22,tileSize:256,crossOrigin:'anonymous',transition:0,wrapX:true,attributions:wmsAttribution(content.descriptor)});
   source.on('tileloaderror',()=>{if(!signal.aborted)current.current.onError('WMS地图载入失败，请检查服务连接、样式或网络。');});
   return {layer:new TileLayer({source}),wms:true,tileUrl:url,connectionRevision:content.connection_revision||1};
  }
  if(content.kind==='vector'){const loaded=features(content.geojson);loaded.forEach((feature,index)=>(feature.setId(index),feature.set('__gsIndex',index)));return {layer:new VectorLayer({source:new VectorSource({features:loaded,wrapX:true}),style:vectorOlStyle(item,content.geojson)}),geojson:content.geojson};}
  if(!content.preview_url||!content.bounds)throw new Error('栅格缺少预览地址或范围');
  let url:string|undefined,source:ImageStatic|undefined;
  try{
   const result=await api('GET',content.preview_url,undefined,signal);if(signal.aborted)throw new Error('预览已取消');
   const bytes=Uint8Array.from(atob(result.data),(c:string)=>c.charCodeAt(0));url=URL.createObjectURL(new Blob([bytes],{type:result.media_type}));
   const extent=transformExtent(content.bounds,'EPSG:4326','EPSG:3857');source=new ImageStatic({url,imageExtent:extent,projection:'EPSG:3857'});
   const projection=map.current!.getView().getProjection(),targetExtent=transformExtent(content.bounds,'EPSG:4326',projection,16);
   const nativeImage:any=(await prepareRasterImage(source,extent,signal)).getImage();const previewSize=Math.max(nativeImage.width||512,nativeImage.height||512);const resolution=Math.max(targetExtent[2]-targetExtent[0],targetExtent[3]-targetExtent[1])/previewSize;
   const image:any=await prepareRasterImage(source,targetExtent,signal,{projection,resolution});
   const canvasImage=image.getImage(),actualExtent=image.getExtent();
   const repeating=new ImageCanvasSource({projection,ratio:1,canvasFunction:(viewExtent,resolution,pixelRatio,size)=>{
    const canvas=document.createElement('canvas');canvas.width=size[0];canvas.height=size[1];const ctx=canvas.getContext('2d')!;
    for(const copy of rasterWorldCopies(viewExtent,actualExtent,projection)){
     const x=(copy.extent[0]-viewExtent[0])/resolution*pixelRatio,y=(viewExtent[3]-copy.extent[3])/resolution*pixelRatio;
     ctx.drawImage(canvasImage,x,y,(copy.extent[2]-copy.extent[0])/resolution*pixelRatio,(copy.extent[3]-copy.extent[1])/resolution*pixelRatio);
    }
    return canvas;
   }});
   return {layer:new ImageLayer({source:repeating}),url,originalSource:source, item, legend:result.raster_legend, legendKey:mapLayerKey(item,content,projection.getCode())};
  }catch(error){source?.dispose();if(url)URL.revokeObjectURL(url);throw error;}
 }
 function updateLayer(value:any,item:any,order:number){
  const layer=value.layer;layer.set('workspace',true);layer.set('gisLayerId',item.id);
  if(layer.getVisible()!==item.visible)layer.setVisible(item.visible);
  if(layer.getOpacity()!==item.style.opacity)layer.setOpacity(item.style.opacity);
  if(layer.getZIndex()!==order)layer.setZIndex(order);
  if(layer instanceof VectorLayer){const key=JSON.stringify([item.style.color,item.style.outline,item.style.width,item.style.point_color,item.style.point_radius,item.style.line_color,item.style.classification]);if(value.styleKey!==key){value.styleKey=key;layer.setStyle(vectorOlStyle(item,value.geojson));}}
  if(value.wms){const url=wmsTileTemplate(current.current.project.id,item.id,item.resource.version,item.style.wms?.style||'',value.connectionRevision);if(url!==value.tileUrl){value.tileUrl=url;layer.getSource().setUrl(url);}}
 }
 function requestSync(){if(scope.current&&map.current&&stable.current){const p=current.current,owned=map.current;scope.current.gate.run(stable.current.sync(p.project.layers,p.contents,p.project.view.crs||'EPSG:3857').then(()=>{if(map.current===owned){syncDraft();syncSelection();fitCurrent();}}));}}
 useEffect(()=>{
  if(!element.current)return;const abort=new AbortController(),gate=new MapSyncGate();scope.current={signal:abort.signal,gate};if(locatorProject.current!==props.project.id){locator.current=createFitController();locatorProject.current=props.project.id;}
  let instance:OlMap|undefined,resize:ResizeObserver|undefined;
  (async()=>{
   try{
    const code=props.project.view.crs||'EPSG:3857';let projection=getProjection(code);
    if(!projection)projection=registerProjection(await api('GET','/v1/crs/'+code,undefined,abort.signal));
    if(abort.signal.aborted)return;
    const layers:any[]=props.project.view.basemap==='osm'?[new TileLayer({source:new OSM({crossOrigin:'anonymous'})})]:[];
    draftLayer.current=new VectorLayer({source:new VectorSource({wrapX:true}),style:new Style({fill:new Fill({color:'rgba(59,130,246,0.16)'}),stroke:new Stroke({color:'#3b82f6',width:2,lineDash:[5,5]}),image:new CircleStyle({radius:4,fill:new Fill({color:'#3b82f6'})})})});draftLayer.current.setZIndex(1000000);layers.push(draftLayer.current);
    const center=displayCenter(current.current.project.view.center,projection);
    // Zoom persisted in the common project is a ground-resolution scale, independent of CRS units.
    const meters=156543.03392804097*Math.cos(current.current.project.view.center[1]*Math.PI/180)/2**current.current.project.view.zoom;
    const factor=getPointResolution(projection,1,center,'m');
    const scaleControl=new ScaleLine({target:current.current.scaleTarget||document.createElement('div')});scale.current=scaleControl;
    const navigation=controls({rotate:false}),zoom=navigation.getArray().find(control=>control instanceof Zoom);
    navigation.extend([scaleControl,createNorthControl({target:zoom?.element})]);
    instance=new OlMap({target:element.current!,maxTilesLoading:4,layers,controls:navigation,view:new View({projection,center,resolution:meters/factor,minZoom:0,maxZoom:24,...(!projection.canWrapX()&&projection.getExtent()?{extent:projection.getExtent(),constrainOnlyCenter:true}:{})})});map.current=instance;
    const owned=instance;
    selectedLayer.current=new VectorLayer({source:new VectorSource({wrapX:true}),style:new Style({fill:new Fill({color:'rgba(0,210,255,0.18)'}),stroke:new Stroke({color:'#00bddd',width:3}),image:new CircleStyle({radius:8,fill:new Fill({color:'#00d2ff'}),stroke:new Stroke({color:'#fff',width:2})})})});selectedLayer.current.setZIndex(999999);owned.addLayer(selectedLayer.current);
    function hitsAt(pixel:number[]){const hits:any[]=[];owned.forEachFeatureAtPixel(pixel,(feature,layer)=>{const layerId=layer?.get('gisLayerId'),index=feature.get('__gsIndex');if(layerId&&Number.isInteger(index)&&!hits.some(h=>h.layerId===layerId&&h.index===index))hits.push({layerId,index});},{hitTolerance:6});return hits;}
    owned.getViewport().addEventListener('contextmenu',event=>{if(current.current.onDrawPoint||current.current.featureEdit)return;event.preventDefault();const hits=hitsAt(owned.getEventPixel(event));current.current.onMapContext?.({x:event.clientX,y:event.clientY,hits});},{signal:abort.signal});
    const box=new DragBox({condition:event=>Boolean(current.current.selectionMode==='box'&&!current.current.onDrawPoint&&!current.current.featureEdit&&event.originalEvent.button===0)});owned.addInteraction(box);
    box.on('boxend',event=>{const extent=box.getGeometry().getExtent(),hits:any[]=[];owned.getLayers().forEach(layer=>{if(!(layer instanceof VectorLayer)||!layer.getVisible()||!layer.get('gisLayerId')||current.current.activeLayerId&&layer.get('gisLayerId')!==current.current.activeLayerId)return;layer.getSource()?.forEachFeatureIntersectingExtent(extent,(feature:any)=>{hits.push({layerId:layer.get('gisLayerId'),index:feature.get('__gsIndex')});});});current.current.onSelectFeatures?.(hits,Boolean(event.mapBrowserEvent.originalEvent.shiftKey));});
    stable.current=new StableMapLayers({create:createLayer,update:updateLayer,attach:(value:any)=>{owned.addLayer(value.layer);if(value.legend)current.current.onRasterLegend?.(value.item.id,value.legendKey,value.legend);},detach:(value:any)=>owned.removeLayer(value.layer),dispose:(value:any)=>{value.layer.getSource()?.dispose();value.originalSource?.dispose();value.layer.dispose();if(value.url)URL.revokeObjectURL(value.url);},onError:(message:string)=>{if(map.current===owned&&!abort.signal.aborted)current.current.onError(message);}});
    current.current.onRegisterExport?.(async()=>{const epoch=await gate.wait({signal:abort.signal});if(map.current!==instance)throw new Error('地图已切换');const background=getComputedStyle(element.current!).backgroundColor;const blob=await openLayersPng(instance,{signal:abort.signal,background});if(gate.epoch!==epoch)throw new Error('地图图层正在更新，请重试');return blob;});
    instance.on('moveend',()=>{if(abort.signal.aborted)return;try{const view=instance!.getView(),raw=view.getCenter();if(!raw)return;const canonical=normalizeProjectedCoordinate(raw,view.getProjection());if(Math.abs(canonical[0]-raw[0])>1e-7){view.setCenter(canonical);return;}const center=geographicCenter(canonical,view.getProjection());const meters=getPointResolution(view.getProjection(),view.getResolution()!,canonical,'m');const zoom=Math.log2(156543.03392804097*Math.cos(center[1]*Math.PI/180)/meters);if(Number.isFinite(zoom))current.current.onView(center,Math.max(0,Math.min(24,zoom)));}catch(error:any){current.current.onError(error.message);}});
    instance.on('pointermove',event=>{
      if(event.dragging)return;
      const p=current.current;
      element.current!.style.cursor=p.onDrawPoint||p.featureEdit||p.selectionMode==="box"?"crosshair":hitsAt(event.pixel).length?"pointer":"";
      if(!p.onCoordinates)return;
      try{
        const info=coordinateInformation(event.coordinate,owned.getView().getProjection());
        current.current.onCoordinates(info.坐标类型==='投影坐标系'
          ? `${info['投影坐标 X']} / ${info['投影坐标 Y']} ${info.单位}`
          : `${info['WGS84 经度']}°, ${info['WGS84 纬度']}°`);
      }catch{current.current.onCoordinates('');}
    });
    owned.getViewport().addEventListener('pointerleave',()=>current.current.onCoordinates?.(''),{signal:abort.signal});
    instance.on('singleclick',event=>{try{const p=current.current;if(p.onDrawPoint){p.onDrawPoint(geographicCenter(event.coordinate,owned.getView().getProjection()));return;}if(p.featureEdit||p.selectionMode==='box')return;const hit=hitsAt(event.pixel)[0];p.onSelectFeatures?.(hit?[hit]:[],Boolean(event.originalEvent.shiftKey));p.onIdentify(hit?{__gsFeatureSelection:true}:null);}catch(error:any){current.current.onError(error.message);}});
    instance.on('dblclick',event=>{if(current.current.onDrawPoint){event.preventDefault();return false;}});
    resize=new ResizeObserver(()=>instance?.updateSize());resize.observe(element.current!);requestSync();gate.markReady();
   }catch(error:any){if(!abort.signal.aborted){gate.run(Promise.reject(error));gate.markReady();current.current.onError('地图初始化失败：'+error.message);}}
  })();
  return()=>{abort.abort();gate.close();scope.current=null;stable.current?.close();stable.current=null;resize?.disconnect();current.current.onRegisterExport?.(null);instance?.setTarget(undefined);instance?.dispose();map.current=null;draftLayer.current=null;scale.current=null;};
 },[props.project.id,props.project.view.basemap,props.project.view.crs]);
 useEffect(()=>{requestSync();},[props.project.layers,props.contents]);
 useEffect(()=>{const control=scale.current,instance=map.current;if(control&&instance&&props.scaleTarget){control.setMap(null);control.setTarget(props.scaleTarget);control.setMap(instance);}},[props.scaleTarget]);
 useEffect(()=>{fitCurrent();},[props.fit,props.contents]);
 useEffect(()=>{syncDraft();},[props.draft,props.onDrawPoint]);
 useEffect(()=>{syncSelection();},[props.selection,props.featureEdit,props.editedFeatures]);
 useEffect(()=>{
  if(props.visible===false)return;
  const frame=window.requestAnimationFrame(()=>{map.current?.updateSize();fitCurrent();});
  return()=>window.cancelAnimationFrame(frame);
 },[props.visible]);
 useEffect(()=>{
  const instance=map.current;
  if(!props.selectionFit||!instance)return;
  const extent=createEmpty();
  selectedLayer.current?.getSource()?.forEachFeature(feature=>{
    const bounds=feature.getGeometry()?.getExtent();
    if(bounds?.every(Number.isFinite))extend(extent,bounds);
  });
  const size=instance.getSize();
  if(isEmpty(extent)||!size?.[0]||!size[1])return;
  const padding=Math.min(42,Math.floor(Math.min(...size)/5));
  instance.getView().fit(extent,{padding:[padding,padding,padding,padding],maxZoom:18,duration:250});
 },[props.selectionFit]);
 const cursor=props.onDrawPoint||props.featureEdit||props.selectionMode==='box'?'crosshair':undefined;
 return <div className="gs-map" ref={element} style={{cursor}} aria-label="GIS 地图"/>;
}
