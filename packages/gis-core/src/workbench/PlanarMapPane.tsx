import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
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
import {createEmpty,extend,intersects,isEmpty} from 'ol/extent.js';
import {getPointResolution} from 'ol/proj.js';
import {get as getProjection} from 'ol/proj.js';
import type {Content,Project} from './api';
import {api} from './api';
import {MapSyncGate,createFitController} from './mapState.mjs';
import {registerProjection,displayCenter,geographicCenter,normalizeProjectedCoordinate,coordinateInformation} from './mapProjection.mjs';
import {createWrappedRasterSource} from './wrapRaster.mjs';
import {openLayersPng} from './openLayersExport.mjs';
import {StableMapLayers,mapLayerKey} from './stableMapLayers.mjs';
import {prepareRasterImage} from './prepareRasterImage.mjs';
import {vectorOlStyle} from './vectorOlStyle.mjs';
import {wmsTileTemplate,vectorAttribution,wmsAttribution} from './wmsTiles.mjs';
import {SATELLITE_TILE_URL,SATELLITE_ATTRIBUTION} from './globeLayers.mjs';
import {worldBordersGeoJson} from './worldBordersData.mjs';

function hasFiniteCoords(coords:any):boolean{
  if(!Array.isArray(coords))return false;
  if(coords.length>=2&&typeof coords[0]==='number'&&typeof coords[1]==='number')return Number.isFinite(coords[0])&&Number.isFinite(coords[1]);
  return coords.every(hasFiniteCoords);
}

function createBasemapLayers(basemap:string,projection:any,geojsonFormat:GeoJSON,onTileError:()=>void,getTheme?:()=>'dark'|'light'|undefined){
  if(basemap==='osm'){
    const source=new OSM({crossOrigin:'anonymous'});
    source.once('tileloaderror',onTileError);
    return [new TileLayer({source})];
  }
  if(basemap==='satellite'){
    return [new TileLayer({source:new XYZ({url:SATELLITE_TILE_URL,crossOrigin:'anonymous',maxZoom:19,attributions:SATELLITE_ATTRIBUTION})})];
  }
  const canWrap=Boolean(projection.canWrapX());
  const rawFeatures=worldBordersGeoJson();
  let features:any[]=[];
  if(canWrap){
    features=geojsonFormat.readFeatures(rawFeatures,{dataProjection:'EPSG:4326',featureProjection:projection});
  }else{
    const projExtent=projection.getExtent?.();
    let paddedExtent:number[]|null=null;
    if(projExtent&&projExtent.every(Number.isFinite)){
      const dx=Math.max(1,(projExtent[2]-projExtent[0])*1.5);
      const dy=Math.max(1,(projExtent[3]-projExtent[1])*1.5);
      paddedExtent=[projExtent[0]-dx,projExtent[1]-dy,projExtent[2]+dx,projExtent[3]+dy];
    }
    for(const item of rawFeatures.features){
      try{
        const feature=geojsonFormat.readFeature(item,{dataProjection:'EPSG:4326',featureProjection:projection});
        const geom=feature?.getGeometry();
        const raw=(geom as any)?.getCoordinates?.();
        if(!geom||!hasFiniteCoords(raw))continue;
        if(paddedExtent){
          const ext=geom.getExtent();
          if(!ext?.every(Number.isFinite)||!intersects(ext,paddedExtent))continue;
        }
        features.push(feature);
      }catch{
        // Skip border lines outside this regional projection domain.
      }
    }
  }
  const darkBorderStyle=new Style({stroke:new Stroke({color:'#7dd3fc',width:1.25})});
  const darkCoastlineStyle=new Style({stroke:new Stroke({color:'#4b729c',width:0.95})});
  const lightBorderStyle=new Style({stroke:new Stroke({color:'#475569',width:1.25})});
  const lightCoastlineStyle=new Style({stroke:new Stroke({color:'#94a3b8',width:0.95})});
  const layer=new VectorLayer({
    source:new VectorSource({features,wrapX:canWrap}),
    style:feature=>{
      const dark=getTheme?.()==='dark';
      return feature.get('kind')==='border'?(dark?darkBorderStyle:lightBorderStyle):(dark?darkCoastlineStyle:lightCoastlineStyle);
    },
    zIndex:-10,
  });
  return [layer];
}

import {planarMapLink} from './planarMapLink';
import type {MapPaneProps as Props} from './MapPaneProps';
export function PlanarMapPane(props:Props){
 const element=useRef<HTMLDivElement>(null),map=useRef<OlMap|null>(null),current=useRef(props);current.current=props;
 const scope=useRef<any>(null),stable=useRef<any>(null),scale=useRef<ScaleLine|null>(null),locator=useRef(createFitController()),locatorProject=useRef(props.project.id),draftLayer=useRef<VectorLayer<any>|null>(null);
 const format=useRef(new GeoJSON());
 const linkHandle=useRef<ReturnType<typeof planarMapLink>|null>(null);
 const [linkCanvas,setLinkCanvas]=useState<{handle:ReturnType<typeof planarMapLink>;id:string;crs:string;basemap:string}|null>(null);
 useLayoutEffect(()=>{
   if(!props.mapLink||!linkCanvas||linkCanvas.handle!==linkHandle.current||linkCanvas.id!==props.project.id||linkCanvas.crs!==props.project.view.crs||linkCanvas.basemap!==props.project.view.basemap)return;
   return props.mapLink.bind(linkCanvas.handle.canvas);
 },[props.mapLink,linkCanvas,props.project.id,props.project.view.crs,props.project.view.basemap]);
 const basemapLayerRef=useRef<VectorLayer<any>|null>(null);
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
  linkHandle.current?.selectionChanged();
 }
 function fitCurrent(){if(linkHandle.current?.canvas.following())return;const p=current.current;if(p.visible===false)return;const bounds=p.fit?p.contents[p.fit]?.descriptor?.bbox||p.contents[p.fit]?.bounds:null;locator.current.fit(p.fit,bounds,Boolean(map.current),(value:number[])=>{const instance=map.current!;const fitBounds=p.contents[p.fit!]?.kind==='wms'?[value[0],Math.max(-85,value[1]),value[2],Math.min(85,value[3])]:value;const extent=transformExtent(fitBounds,'EPSG:4326',instance.getView().getProjection(),16);if(extent.every(Number.isFinite))instance.getView().fit(extent,{padding:Array(4).fill(p.controlled?Math.round(Math.min(...(instance.getSize()||[500,500]))*.08):45),maxZoom:16,duration:p.controlled?0:300});});}
 function features(geojson:any){return format.current.readFeatures(geojson,{dataProjection:'EPSG:4326',featureProjection:map.current!.getView().getProjection()});}
 function syncDraft(){if(!map.current||!draftLayer.current)return;const source=draftLayer.current.getSource();source?.clear();if(current.current.draft)source?.addFeatures(features(current.current.draft));}
 async function createLayer(item:any,content:Content,signal:AbortSignal){
  if(content.kind==='wms'){
   const url=wmsTileTemplate(current.current.project.id,item.id,item.resource.version,item.style.wms?.style||'',content.connection_revision||1);
   const source=new XYZ({url,projection:'EPSG:3857',maxZoom:22,tileSize:256,crossOrigin:'anonymous',transition:0,wrapX:true,attributions:wmsAttribution(content.descriptor)});
   source.on('tileloaderror',()=>{if(!signal.aborted)current.current.onError('WMS地图载入失败，请检查服务连接、样式或网络。');});
   return {layer:new TileLayer({source}),wms:true,tileUrl:url,connectionRevision:content.connection_revision||1};
  }
  if(content.kind==='vector'){const loaded=features(content.geojson);loaded.forEach((feature,index)=>(feature.setId(index),feature.set('__gsIndex',index)));return {layer:new VectorLayer({source:new VectorSource({features:loaded,wrapX:true,attributions:vectorAttribution(content.descriptor)}),style:vectorOlStyle(item,content.geojson)}),geojson:content.geojson};}
  if(!content.preview_url||!content.bounds)throw new Error('栅格缺少预览地址或范围');
  let url:string|undefined,source:ImageStatic|undefined;
  try{
   const result=await (current.current.loadPreview?.(content,signal)??api('GET',content.preview_url,undefined,signal));if(signal.aborted)throw new Error('预览已取消');
   const bytes=Uint8Array.from(atob(result.data),(c:string)=>c.charCodeAt(0));url=URL.createObjectURL(new Blob([bytes],{type:result.media_type}));
   const extent=transformExtent(content.bounds,'EPSG:4326','EPSG:3857');source=new ImageStatic({url,imageExtent:extent,projection:'EPSG:3857'});
   const projection=map.current!.getView().getProjection(),targetExtent=transformExtent(content.bounds,'EPSG:4326',projection,16);
   const nativeImage:any=(await prepareRasterImage(source,extent,signal)).getImage();const previewSize=Math.max(nativeImage.width||512,nativeImage.height||512);const resolution=Math.max(targetExtent[2]-targetExtent[0],targetExtent[3]-targetExtent[1])/previewSize;
   const image:any=await prepareRasterImage(source,targetExtent,signal,{projection,resolution});
   const canvasImage=image.getImage(),actualExtent=image.getExtent();
   const repeating=createWrappedRasterSource(canvasImage,actualExtent,projection);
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
  let instance:OlMap|undefined,resize:ResizeObserver|undefined,resizing=false;
  (async()=>{
   try{
    const code=props.project.view.crs||'EPSG:3857';let projection=getProjection(code);
    if(!projection)projection=registerProjection(await api('GET','/v1/crs/'+code,undefined,abort.signal));
    if(abort.signal.aborted)return;
    const basemapLayers=createBasemapLayers(props.project.view.basemap,projection,format.current,()=>{
      if(!abort.signal.aborted)current.current.onError('OSM 底图瓦片加载失败，请检查网络或切换到空白底图。');
    },()=>current.current.theme);
    basemapLayerRef.current=basemapLayers[0] instanceof VectorLayer?basemapLayers[0]:null;
    const layers:any[]=[...basemapLayers];
    draftLayer.current=new VectorLayer({source:new VectorSource({wrapX:true}),style:new Style({fill:new Fill({color:'rgba(59,130,246,0.16)'}),stroke:new Stroke({color:'#3b82f6',width:2,lineDash:[5,5]}),image:new CircleStyle({radius:4,fill:new Fill({color:'#3b82f6'})})})});draftLayer.current.setZIndex(1000000);layers.push(draftLayer.current);
    const center=displayCenter(current.current.project.view.center,projection);
    // Zoom persisted in the common project is a ground-resolution scale, independent of CRS units.
    const meters=156543.03392804097*Math.cos(current.current.project.view.center[1]*Math.PI/180)/2**current.current.project.view.zoom;
    const factor=getPointResolution(projection,1,center,'m');
    const scaleControl=new ScaleLine({target:current.current.scaleTarget||document.createElement('div')});scale.current=scaleControl;
    const navigation=controls({rotate:false}),zoom=navigation.getArray().find(control=>control instanceof Zoom);
    navigation.extend([scaleControl,createNorthControl({target:zoom?.element})]);
    instance=new OlMap({target:element.current!,maxTilesLoading:4,layers,controls:navigation,view:new View({projection,center,rotation:props.controlled?-props.project.view.bearing*Math.PI/180:0,resolution:meters/factor,minZoom:0,maxZoom:24,...(!projection.canWrapX()&&projection.getExtent()?{extent:projection.getExtent(),constrainOnlyCenter:true}:{})})});map.current=instance;
    const owned=instance;
    selectedLayer.current=new VectorLayer({source:new VectorSource({wrapX:true}),style:new Style({fill:new Fill({color:'rgba(0,210,255,0.18)'}),stroke:new Stroke({color:'#00bddd',width:3}),image:new CircleStyle({radius:8,fill:new Fill({color:'#00d2ff'}),stroke:new Stroke({color:'#fff',width:2})})})});selectedLayer.current.setZIndex(999999);owned.addLayer(selectedLayer.current);
    const link=planarMapLink(owned,{live:()=>!abort.signal.aborted&&map.current===owned&&current.current.visible!==false,selection:()=>{
      const source=selectedLayer.current?.getSource(),count=current.current.selection?.length||0;
      if(!count||source?.getFeatures().length!==count)return null;
      const bounds=source.getExtent();return bounds?.every(Number.isFinite)?{bounds:bounds.slice(),count}:null;
    }});
    linkHandle.current=link;setLinkCanvas({handle:link,id:props.project.id,crs:props.project.view.crs,basemap:props.project.view.basemap});
    // Keep pointer-coordinate readout available for comparison; ignore any
    // navigation/editing gestures on this temporary read-only camera.
    for(const type of ['pointerdown','wheel','click','dblclick','contextmenu','keydown']){
      element.current!.addEventListener(type,e=>{if(link.canvas.following()){e.preventDefault();e.stopImmediatePropagation();}},{capture:true,passive:false,signal:abort.signal});
    }
    function hitsAt(pixel:number[]){const hits:any[]=[];owned.forEachFeatureAtPixel(pixel,(feature,layer)=>{const layerId=layer?.get('gisLayerId'),index=feature.get('__gsIndex');if(layerId&&Number.isInteger(index)&&!hits.some(h=>h.layerId===layerId&&h.index===index))hits.push({layerId,index});},{hitTolerance:6});return hits;}
    owned.getViewport().addEventListener('contextmenu',event=>{if(current.current.onDrawPoint||current.current.featureEdit)return;event.preventDefault();const hits=hitsAt(owned.getEventPixel(event));current.current.onMapContext?.({x:event.clientX,y:event.clientY,hits});},{signal:abort.signal});
    const box=new DragBox({condition:event=>Boolean(current.current.selectionMode==='box'&&!current.current.onDrawPoint&&!current.current.featureEdit&&event.originalEvent.button===0)});owned.addInteraction(box);
    box.on('boxend',event=>{const extent=box.getGeometry().getExtent(),hits:any[]=[];owned.getLayers().forEach(layer=>{if(!(layer instanceof VectorLayer)||!layer.getVisible()||!layer.get('gisLayerId')||current.current.activeLayerId&&layer.get('gisLayerId')!==current.current.activeLayerId)return;layer.getSource()?.forEachFeatureIntersectingExtent(extent,(feature:any)=>{hits.push({layerId:layer.get('gisLayerId'),index:feature.get('__gsIndex')});});});current.current.onSelectFeatures?.(hits,Boolean(event.mapBrowserEvent.originalEvent.shiftKey));});
    stable.current=new StableMapLayers({create:createLayer,update:updateLayer,attach:(value:any)=>{owned.addLayer(value.layer);if(value.legend)current.current.onRasterLegend?.(value.item.id,value.legendKey,value.legend);},detach:(value:any)=>owned.removeLayer(value.layer),dispose:(value:any)=>{value.layer.getSource()?.dispose();value.originalSource?.dispose();value.layer.dispose();if(value.url)URL.revokeObjectURL(value.url);},onError:(message:string)=>{if(map.current===owned&&!abort.signal.aborted)current.current.onError(message);}});
    current.current.onRegisterExport?.(async()=>{const epoch=await gate.wait({signal:abort.signal});if(map.current!==instance)throw new Error('地图已切换');const background=getComputedStyle(element.current!).backgroundColor;const blob=await openLayersPng(instance,{signal:abort.signal,background});if(gate.epoch!==epoch)throw new Error('地图图层正在更新，请重试');return blob;});
    instance.on('moveend',()=>{if(abort.signal.aborted||resizing||link.suppressMoveEnd())return;try{const view=instance!.getView(),raw=view.getCenter();if(!raw)return;const canonical=normalizeProjectedCoordinate(raw,view.getProjection());if(Math.abs(canonical[0]-raw[0])>1e-7){view.setCenter(canonical);return;}const center=geographicCenter(canonical,view.getProjection());const meters=getPointResolution(view.getProjection(),view.getResolution()!,canonical,'m');const zoom=Math.log2(156543.03392804097*Math.cos(center[1]*Math.PI/180)/meters);if(Number.isFinite(zoom))current.current.onView(center,Math.max(0,Math.min(24,zoom)),...(current.current.controlled?[{bearing:((540-view.getRotation()*180/Math.PI)%360)-180,pitch:0}]:[]));}catch(error:any){current.current.onError(error.message);}});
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
    let lastWidth=element.current!.clientWidth,lastHeight=element.current!.clientHeight;
    resize=new ResizeObserver(()=>{
      const el=element.current;
      if(!el||abort.signal.aborted||!instance)return;
      const width=el.clientWidth,height=el.clientHeight;
      if(width<=0||height<=0||(width===lastWidth&&height===lastHeight))return;
      lastWidth=width;lastHeight=height;
      resizing=true;
      try{
        instance.updateSize();
        if(typeof (instance as any).renderSync==='function')(instance as any).renderSync();
      }finally{resizing=false;}
    });
    resize.observe(element.current!);requestSync();gate.markReady();
   }catch(error:any){if(!abort.signal.aborted){gate.run(Promise.reject(error));gate.markReady();current.current.onError('地图初始化失败：'+error.message);}}
  })();
  return()=>{abort.abort();linkHandle.current?.canvas.restore();linkHandle.current=null;gate.close();scope.current=null;stable.current?.close();stable.current=null;basemapLayerRef.current=null;resize?.disconnect();current.current.onRegisterExport?.(null);instance?.setTarget(undefined);instance?.dispose();map.current=null;draftLayer.current=null;scale.current=null;};
 },[props.project.id,props.project.view.basemap,props.project.view.crs]);
 useEffect(()=>{
  const instance=map.current;
  if(!props.controlled||!instance||linkHandle.current?.canvas.following())return;
  const target=props.project.view,view=instance.getView(),projection=view.getProjection();
  const center=displayCenter(target.center,projection);
  const meters=156543.03392804097*Math.cos(target.center[1]*Math.PI/180)/2**target.zoom;
  const resolution=meters/getPointResolution(projection,1,center,'m');
  if(!center.every(Number.isFinite)||!Number.isFinite(resolution))return;
  const old=view.getCenter();
  if(!old||Math.hypot(old[0]-center[0],old[1]-center[1])>resolution*.01)view.setCenter(center);
  if(Math.abs((view.getResolution()||0)/resolution-1)>1e-6)view.setResolution(resolution);
  const angle=-target.bearing*Math.PI/180;
  if(Math.abs(view.getRotation()-angle)>1e-6)view.setRotation(angle);
 },[props.controlled,props.project.view.center[0],props.project.view.center[1],props.project.view.zoom,props.project.view.bearing]);
 useEffect(()=>{basemapLayerRef.current?.changed?.();},[props.theme]);
 useEffect(()=>{requestSync();},[props.project.layers,props.contents]);
 useEffect(()=>{const control=scale.current,instance=map.current;if(control&&instance&&props.scaleTarget){control.setMap(null);control.setTarget(props.scaleTarget);control.setMap(instance);}},[props.scaleTarget]);
 useEffect(()=>{fitCurrent();},[props.fit,props.contents]);
 useEffect(()=>{syncDraft();},[props.draft]);
 useEffect(()=>{syncSelection();},[props.selection,props.featureEdit,props.editedFeatures]);
 useEffect(()=>{
  if(props.visible===false)return;
  const frame=window.requestAnimationFrame(()=>{map.current?.updateSize();fitCurrent();});
  return()=>window.cancelAnimationFrame(frame);
 },[props.visible]);
 useEffect(()=>{
  const instance=map.current;
  if(!props.selectionFit||!instance||linkHandle.current?.canvas.following())return;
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
