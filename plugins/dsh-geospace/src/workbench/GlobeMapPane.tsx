import React,{useEffect,useRef,useState} from 'react';
import {Map as GlobeMap,ScaleControl,setWorkerUrl} from 'maplibre-gl';
import workerSource from 'geospace-globe-worker';
import type {Content} from './api';
import type {MapPaneProps} from './MapPaneProps';
import {api} from './api';
import {MapSyncGate,createFitController} from './mapState.mjs';
import {StableMapLayers} from './stableMapLayers.mjs';
import {mapPng} from './mapExport.mjs';
import {globeStyle,globeCamera,projectCamera,rasterCorners,vectorSpecs,canonicalLongitude} from './globeLayers.mjs';
import {GlobeNavigationControl} from './globeNavigation.mjs';
import {graduatedModel} from './vectorClassification.mjs';
import {wmsTileTemplate,wmsAttribution} from './wmsTiles.mjs';
let workerUrl:string|undefined,workerUsers=0;
function acquireWorker(){if(!workerUrl)workerUrl=URL.createObjectURL(new Blob([workerSource],{type:'text/javascript'}));setWorkerUrl(workerUrl);workerUsers++;return ()=>{if(--workerUsers===0&&workerUrl){URL.revokeObjectURL(workerUrl);workerUrl=undefined;}};}
const draftStyle={color:'#3b82f6',outline:'#3b82f6',width:2,opacity:0.55};
const empty={type:'FeatureCollection',features:[]} as const;
export function GlobeMapPane(props:MapPaneProps){
 const element=useRef<HTMLDivElement>(null),map=useRef<GlobeMap|null>(null),current=useRef(props);current.current=props;
 const stable=useRef<any>(null),scope=useRef<any>(null),counter=useRef(0),scale=useRef<{control:ScaleControl;element:HTMLElement}|null>(null);
 const locator=useRef(createFitController()),locatorProject=useRef(props.project.id),[ready,setReady]=useState(false);
 function fitCurrent(){const p=current.current,bounds=p.fit?p.contents[p.fit]?.descriptor?.bbox||p.contents[p.fit]?.bounds:null;locator.current.fit(p.fit,bounds,ready||Boolean(scope.current?.ready),value=>{map.current!.fitBounds([[value[0],Math.max(-85,value[1])],[value[2],Math.min(85,value[3])]],{padding:45,maxZoom:15,duration:300});});}
 function syncDraft(){const instance=map.current;if(!instance||!scope.current?.ready)return;(instance.getSource('gs-draft') as any)?.setData(current.current.draft||empty);instance.getCanvas().style.cursor=current.current.onDrawPoint?'crosshair':'';if(current.current.onDrawPoint)instance.doubleClickZoom.disable();else instance.doubleClickZoom.enable();}
 async function createLayer(item:any,content:Content,signal:AbortSignal){
  const id='gs-layer-'+(++counter.current),specs=content.kind==='vector'?vectorSpecs(id,item.style):[{id:id+'-image',type:'raster',source:id,paint:{'raster-opacity':item.style.opacity,'raster-fade-duration':0}}];
  if(content.kind==='vector')return {id,specs,source:{type:'geojson',data:content.geojson},item,order:0};
  if(content.kind==='wms'){const url=wmsTileTemplate(current.current.project.id,item.id,item.resource.version,item.style.wms?.style||'',content.connection_revision||1);return {id,specs,source:{type:'raster',tiles:[url],tileSize:256,maxzoom:22,attribution:wmsAttribution(content.descriptor)},tileUrl:url,connectionRevision:content.connection_revision||1,item,order:0};}
  if(!content.preview_url||!content.bounds)throw new Error('栅格缺少预览地址或范围');
  let url:string|undefined;
  try{const result=await api('GET',content.preview_url,undefined,signal);if(signal.aborted)throw new Error('预览已取消');const bytes=Uint8Array.from(atob(result.data),(c:string)=>c.charCodeAt(0));url=URL.createObjectURL(new Blob([bytes],{type:result.media_type}));
   const image=new Image();image.src=url;await image.decode();if(signal.aborted)throw new Error('预览已取消');
   return {id,specs,source:{type:'image',url,coordinates:rasterCorners(content.bounds)},url,item,order:0};
  }catch(error){if(url)URL.revokeObjectURL(url);throw error;}
 }
 function updateLayer(value:any,item:any,order:number){value.item=item;value.order=order;const instance=map.current;if(!instance)return;
  if(value.source.type==='geojson'){const key=JSON.stringify(item.style.classification||null);if(value.classificationKey!==key){value.classificationKey=key;value.classification=graduatedModel(value.source.data,item.style.classification);}}
  if(value.source.type==='raster'){const url=wmsTileTemplate(current.current.project.id,item.id,item.resource.version,item.style.wms?.style||'',value.connectionRevision);if(url!==value.tileUrl){value.tileUrl=url;value.source.tiles=[url];(instance.getSource(value.id) as any)?.setTiles([url]);}}
  const specs=value.source.type==='geojson'?vectorSpecs(value.id,item.style,value.classification):[{id:value.id+'-image',paint:{'raster-opacity':item.style.opacity,'raster-fade-duration':0}}];
  value.specs=specs.map((spec:any,index:number)=>({...value.specs[index],paint:spec.paint}));
  for(const spec of value.specs)if(instance.getLayer(spec.id)){instance.setLayoutProperty(spec.id,'visibility',item.visible?'visible':'none');for(const [key,val] of Object.entries(spec.paint))instance.setPaintProperty(spec.id,key,val);}
 }
 function reorder(){const instance=map.current;if(!instance||!stable.current)return;const values=Array.from(stable.current.records.values() as Iterable<any>).map(record=>record.value).sort((a,b)=>a.order-b.order);for(const value of values)for(const spec of value.specs)if(instance.getLayer(spec.id))instance.moveLayer(spec.id,'gs-draft-fill');}
 function requestSync(){const owned=map.current;if(!owned||!scope.current?.ready||!stable.current)return;const p=current.current;scope.current.gate.run(stable.current.sync(p.project.layers,p.contents,'globe-WGS84').then(()=>{if(map.current===owned){reorder();syncDraft();fitCurrent();}}));}
 useEffect(()=>{
  if(!element.current)return;setReady(false);const abort=new AbortController(),gate=new MapSyncGate(),releaseWorker=acquireWorker();scope.current={signal:abort.signal,gate,ready:false};
  if(locatorProject.current!==props.project.id){locator.current=createFitController();locatorProject.current=props.project.id;}
  let instance:GlobeMap|undefined,resize:ResizeObserver|undefined,scaleControl:ScaleControl|undefined;
  try{
   instance=new GlobeMap({container:element.current,style:globeStyle(props.project.view.basemap) as any,...globeCamera(props.project.view),minZoom:-1,maxZoom:23,maxPitch:85,canvasContextAttributes:{preserveDrawingBuffer:true},attributionControl:{compact:true}});map.current=instance;const owned=instance;
   const navigation=new GlobeNavigationControl();instance.addControl(navigation, 'top-right');
   scaleControl=new ScaleControl({unit:'metric',maxWidth:90});const scaleElement=scaleControl.onAdd(instance);(current.current.scaleTarget||document.createElement('span')).appendChild(scaleElement);scale.current={control:scaleControl,element:scaleElement};
   stable.current=new StableMapLayers({create:createLayer,update:updateLayer,attach:(value:any)=>{owned.addSource(value.id,value.source);for(const spec of value.specs)owned.addLayer({...spec,layout:{visibility:value.item.visible?'visible':'none'}},'gs-draft-fill');},detach:(value:any)=>{for(const spec of value.specs)if(owned.getLayer(spec.id))owned.removeLayer(spec.id);},dispose:(value:any)=>{if(owned.getSource(value.id))owned.removeSource(value.id);if(value.url)URL.revokeObjectURL(value.url);},onError:(message:string)=>{if(map.current===owned&&!abort.signal.aborted)current.current.onError(message);}});
   current.current.onRegisterExport?.(async()=>{const epoch=await gate.wait({signal:abort.signal});if(map.current!==owned)throw new Error('地图已切换');const blob=await mapPng(owned,{signal:abort.signal});if(epoch!==gate.epoch)throw new Error('地图图层正在更新，请重试');return blob;});
   instance.once('style.load',()=>{if(abort.signal.aborted||map.current!==owned)return;owned.addSource('gs-draft',{type:'geojson',data:empty as any});for(const spec of vectorSpecs('gs-draft',draftStyle))owned.addLayer(spec as any);scope.current.ready=true;navigation.setReady(true);setReady(true);syncDraft();requestSync();gate.markReady();});
   instance.on('moveend',()=>{if(abort.signal.aborted)return;const camera=projectCamera(owned);current.current.onView(camera.center,camera.zoom,{bearing:camera.bearing,pitch:camera.pitch});});
   instance.on('click',event=>{const position:[number,number]=[canonicalLongitude(event.lngLat.lng),event.lngLat.lat];if(current.current.onDrawPoint){current.current.onDrawPoint(position);return;}const ids=Array.from(stable.current?.records.values() as Iterable<any>||[]).flatMap(record=>record.value.specs.map((spec:any)=>spec.id));const feature=ids.length?owned.queryRenderedFeatures(event.point,{layers:ids})[0]:undefined;current.current.onIdentify({__gsPosition:{地图坐标系:'EPSG:4326',坐标类型:'地理坐标系',单位:'度','WGS84 经度':+position[0].toFixed(6),'WGS84 纬度':+position[1].toFixed(6)},...(feature?{__gsProperties:feature.properties}:{})});});
   let tileErrorReported=false;instance.on('error',event=>{if(abort.signal.aborted||tileErrorReported)return;tileErrorReported=true;const message=event.error?.message||'请检查网络或切换空白底图';current.current.onError(message.includes('/api/geospace/wms?')?'WMS地图瓦片载入失败，请在“数据 → GeoServer / WMS”中刷新或重新连接服务。':'三维地图资源载入失败：'+message);});
   resize=new ResizeObserver(()=>owned.resize());resize.observe(element.current);
  }catch(error:any){gate.run(Promise.reject(error));gate.markReady();current.current.onError('三维地图初始化失败：'+error.message+'。请切回二维地图并检查 WebGL 支持。');}
  return()=>{abort.abort();gate.close();scope.current=null;stable.current?.close();stable.current=null;resize?.disconnect();scaleControl?.onRemove();scale.current=null;current.current.onRegisterExport?.(null);instance?.remove();map.current=null;releaseWorker();};
 },[props.project.id,props.project.view.basemap]);
 useEffect(()=>{requestSync();},[props.project.layers,props.contents]);
 useEffect(()=>{if(props.scaleTarget&&scale.current)props.scaleTarget.appendChild(scale.current.element);},[props.scaleTarget]);
 useEffect(()=>{fitCurrent();},[props.fit,props.contents,ready]);
 useEffect(()=>{syncDraft();},[props.draft,props.onDrawPoint,ready]);
 return <div className="gs-map gs-globe" ref={element} aria-label="三维 GIS 地球"/>;
}
