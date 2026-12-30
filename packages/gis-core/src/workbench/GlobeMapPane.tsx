import {SceneLab} from './SceneLab';
import React,{useEffect,useRef,useState} from 'react';
import {Map as GlobeMap,ScaleControl} from 'maplibre-gl';
import type {Content} from './api';
import type {MapPaneProps} from './MapPaneProps';
import {api} from './api';
import {MapSyncGate,createFitController} from './mapState.mjs';
import {StableMapLayers,mapLayerKey} from './stableMapLayers.mjs';
import {mapPng} from './mapExport.mjs';
import {blankGlobeColors,globeSky,globeStyle,globeCamera,projectCamera,rasterCorners,vectorSpecs,canonicalLongitude} from './globeLayers.mjs';
import {acquireGlobeWorker} from './globeWorker.mjs';
import {SceneControls} from './SceneControls';
import {GlobeNavigationControl} from './globeNavigation.mjs';
import {graduatedModel} from './vectorClassification.mjs';
import {wmsTileTemplate,vectorAttribution,wmsAttribution} from './wmsTiles.mjs';
import {activeTerrain,tileSource,solarLight} from './globeTerrain.mjs';
import {splitElevated} from './elevatedGeometry.mjs';
import {elevationLayer} from './elevatedLayer.mjs';
const draftStyle={color:'#3b82f6',outline:'#3b82f6',width:2,opacity:0.55};
const empty={type:'FeatureCollection',features:[]} as const;
export function GlobeMapPane(props:MapPaneProps){
 const element=useRef<HTMLDivElement>(null),map=useRef<GlobeMap|null>(null),current=useRef(props);current.current=props;
 const stable=useRef<any>(null),scope=useRef<any>(null),counter=useRef(0),scale=useRef<{control:ScaleControl;element:HTMLElement}|null>(null);
 const locator=useRef(createFitController()),locatorProject=useRef(props.project.id),[ready,setReady]=useState(false);
 const [lab,setLab]=useState(false);
 const [shade,setShade]=useState(false);
 const [sun,setSun]=useState({day:172,hour:9,enabled:false});
 const [measuring,setMeasuring]=useState(false),[points,setPoints]=useState<[number,number][]>([]);
 const [profile,setProfile]=useState<import('./Profile').ProfileData>();
 const measuringRef=useRef(false);measuringRef.current=measuring;
 const terrain=activeTerrain(props.project.layers,props.contents,props.project.view.terrain_source);
 function fitCurrent(){const p=current.current;if(p.visible===false)return;const bounds=p.fit?p.contents[p.fit]?.descriptor?.bbox||p.contents[p.fit]?.bounds:null;locator.current.fit(p.fit,bounds,ready||Boolean(scope.current?.ready),value=>{map.current!.fitBounds([[value[0],Math.max(-85,value[1])],[value[2],Math.min(85,value[3])]],{padding:p.controlled?Math.round(Math.min(element.current!.clientWidth,element.current!.clientHeight)*.08):45,maxZoom:15,duration:p.controlled?0:300});});}
 function syncSelection(){
  const instance=map.current;
  const source=instance?.getSource('gs-selection') as any;
  if(!source)return;
  const props=current.current;
  let trigger3D=false;
  for(const [layerId,record] of stable.current?.records||[]){
    const picked=new Set((props.selection||[]).filter(h=>h.layerId===layerId).map(h=>h.index));
    if(record.value.elevated){record.value.elevated.selected=picked;trigger3D=true;}
    if(record.value.source?.type==='geojson'&&typeof instance?.setFeatureState==='function'){
      const prev:Set<number>=record.value.selectedState||new Set();
      for(const fid of prev)if(!picked.has(fid))instance.setFeatureState({source:record.value.id,id:fid},{selected:false});
      for(const fid of picked)if(!prev.has(fid))instance.setFeatureState({source:record.value.id,id:fid},{selected:true});
      record.value.selectedState=picked;
    }
  }
  const features=(props.selection||[]).flatMap(hit=>{
   const layer=props.project.layers.find(item=>item.id===hit.layerId&&item.visible);
   if(!layer||layer.style?.extrusion?.enabled)return [];
   const feature=stable.current?.records.get(hit.layerId)?.value.source.data?.features?.[hit.index];
   return feature?[feature]:[];
  });
  source.setData({type:'FeatureCollection',features});
  if(trigger3D)instance?.triggerRepaint();
 }
 function syncDraft(){const instance=map.current;if(!instance||!scope.current?.ready)return;(instance.getSource('gs-draft') as any)?.setData(current.current.draft||empty);instance.getCanvas().style.cursor=current.current.onDrawPoint?'crosshair':'';if(current.current.onDrawPoint)instance.doubleClickZoom.disable();else instance.doubleClickZoom.enable();}
 async function createLayer(item:any,content:Content,signal:AbortSignal){
  const view=current.current.project.view;
  const id='gs-layer-'+(++counter.current),specs=content.kind==='vector'?vectorSpecs(id,item.style,null,view):[{id:id+'-image',type:'raster',source:id,paint:{'raster-opacity':item.style.opacity,'raster-fade-duration':0}}];
  if(content.kind==='vector'){
    const mesh=splitElevated(content.geojson,{factor:view.vertical_exaggeration??1,base:view.elevation_base??0,clampBase:Boolean(view.elevation_clamp_base),extrusion:item.style.extrusion||null});
    return {id,specs,source:{type:'geojson',data:mesh.ground,generateId:true,attribution:vectorAttribution(content.descriptor)},geojson:content.geojson,extrusionKey:JSON.stringify(item.style.extrusion||null),selectedState:new Set<number>(),item,order:0,
      elevated:mesh.runs.length?elevationLayer(id+'-z',mesh,content.geojson.features):null};
  }
  if(content.kind==='wms'){const url=wmsTileTemplate(current.current.project.id,item.id,item.resource.version,item.style.wms?.style||'',content.connection_revision||1);return {id,specs,source:{type:'raster',tiles:[url],tileSize:256,maxzoom:22,attribution:wmsAttribution(content.descriptor)},tileUrl:url,connectionRevision:content.connection_revision||1,item,order:0};}
  if(!content.preview_url||!content.bounds)throw new Error('栅格缺少预览地址或范围');
  if(Math.max(content.descriptor?.width,content.descriptor?.height)>512){
    const path='/v1/projects/'+current.current.project.id+'/layers/'+item.id+'/imagery';
    const pane=new URLSearchParams(content.preview_url.split('?')[1]||'').get('pane');
    const query=pane?'?pane='+pane:'';
    try{
      const info=await api('GET',path+query,undefined,signal);
      const {bounds,maxzoom}=tileSource(current.current.project.id,item,content);
      const tiles=['gsdem://tiles'+path+'/'+info.key+'/{z}/{x}/{y}.png'+query];
      return {id,specs,source:{type:'raster',tiles,tileSize:256,bounds,maxzoom},item,order:0,
        legend:info.raster_legend,legendKey:mapLayerKey(item,content,'globe-WGS84')};
    }catch(error){if(signal.aborted)throw error;} // Older hosts provide only a preview.
  }
  let url:string|undefined;
  try{const result=await (current.current.loadPreview?.(content,signal)??api('GET',content.preview_url,undefined,signal));if(signal.aborted)throw new Error('预览已取消');const bytes=Uint8Array.from(atob(result.data),(c:string)=>c.charCodeAt(0));url=URL.createObjectURL(new Blob([bytes],{type:result.media_type}));
   const image=new Image();image.src=url;await image.decode();if(signal.aborted)throw new Error('预览已取消');
   return {id,specs,source:{type:'image',url,coordinates:rasterCorners(content.bounds)},url,item,order:0,legend:result.raster_legend,legendKey:mapLayerKey(item,content,'globe-WGS84')};
  }catch(error){if(url)URL.revokeObjectURL(url);throw error;}
 }
 function updateLayer(value:any,item:any,order:number){value.item=item;value.order=order;const instance=map.current;if(!instance)return;
  // Pane camera changes may produce fresh layer objects with identical paint.
  const paintKey=JSON.stringify([item.visible,item.style]);
  if(value.paintKey===paintKey)return;
  value.paintKey=paintKey;
  const view=current.current.project.view;
  if(value.source.type==='geojson'){const key=JSON.stringify(item.style.classification||null);if(value.classificationKey!==key){value.classificationKey=key;value.classification=graduatedModel(value.source.data,item.style.classification);}}
  if(value.elevated){
    const nextExtKey=JSON.stringify(item.style.extrusion||null);
    if(value.geojson&&value.extrusionKey!==nextExtKey){
      value.extrusionKey=nextExtKey;
      const nextMesh=splitElevated(value.geojson,{factor:view.vertical_exaggeration??1,base:view.elevation_base??0,clampBase:Boolean(view.elevation_clamp_base),extrusion:item.style.extrusion||null});
      value.elevated.replaceMesh(nextMesh);
    }
    value.elevated.item=item;
    value.elevated.model=value.classification;
    value.elevated.exaggeration=view.vertical_exaggeration??1;
    value.elevated.elevationBase=view.elevation_base??0;
    value.elevated.clampBase=Boolean(view.elevation_clamp_base);
  }
  if(value.source.type==='raster'&&value.tileUrl){const url=wmsTileTemplate(current.current.project.id,item.id,item.resource.version,item.style.wms?.style||'',value.connectionRevision);if(url!==value.tileUrl){value.tileUrl=url;value.source.tiles=[url];(instance.getSource(value.id) as any)?.setTiles([url]);}}
  const specs=value.source.type==='geojson'?vectorSpecs(value.id,item.style,value.classification,view):[{id:value.id+'-image',paint:{'raster-opacity':item.style.opacity,'raster-fade-duration':0}}];
  value.specs=specs.map((spec:any,index:number)=>({...value.specs[index],...spec}));
  for(const spec of value.specs)if(instance.getLayer(spec.id)){
    const visible=item.visible&&spec.layout?.visibility!=='none';
    instance.setLayoutProperty(spec.id,'visibility',visible?'visible':'none');
    if(spec.filter&&typeof (instance as any).setFilter==='function')(instance as any).setFilter(spec.id,spec.filter);
    for(const [key,val] of Object.entries(spec.paint))instance.setPaintProperty(spec.id,key,val);
  }
 }
 function reorder(){const instance=map.current;if(!instance||!stable.current)return;const values=Array.from(stable.current.records.values() as Iterable<any>).map(record=>record.value).sort((a,b)=>a.order-b.order);const key=values.map(v=>v.id).join(',');
 if(scope.current.orderKey===key)return;
 scope.current.orderKey=key;
 for(const value of values){for(const spec of [...value.specs,...(value.elevated?[value.elevated]:[])])if(instance.getLayer(spec.id))instance.moveLayer(spec.id,instance.getLayer('gs-shade')?'gs-shade':'gs-selection-fill');}}
 function syncTerrain(){
  const instance=map.current,state=scope.current,p=current.current;
  if(!instance||!state?.ready)return;
  const layer=activeTerrain(p.project.layers,p.contents,p.project.view.terrain_source);
  const base=p.project.view.elevation_base??0;
  const clamp=Boolean(p.project.view.elevation_clamp_base);
  const exaggeration=p.project.view.vertical_exaggeration??1;
  const source=layer&&tileSource(p.project.id,layer,p.contents[layer.id],{base,clamp});
  const key=source?.tiles[0];
  if(key===state.terrainKey){
    if(key&&state.terrainExaggeration!==exaggeration){
      instance.setTerrain({source:'gs-terrain',exaggeration});
      state.terrainExaggeration=exaggeration;
    }
    return;
  }
  if(state.terrainKey){instance.setTerrain(null);instance.removeSource('gs-terrain');}
  if(source){
    instance.addSource('gs-terrain',source);
    instance.setTerrain({source:'gs-terrain',exaggeration});
  }
  state.terrainKey=key;
  state.terrainExaggeration=key?exaggeration:undefined;
 }
 function requestSync(){const owned=map.current;if(!owned||!scope.current?.ready||!stable.current)return;const p=current.current;scope.current.gate.run(stable.current.sync(p.project.layers,p.contents,'globe-WGS84').then(()=>{if(map.current===owned){reorder();syncDraft();syncSelection();fitCurrent();}}));}
 useEffect(()=>{
  if(!element.current)return;setReady(false);const abort=new AbortController(),gate=new MapSyncGate(),releaseWorker=acquireGlobeWorker();scope.current={signal:abort.signal,gate,ready:false};
  if(locatorProject.current!==props.project.id){locator.current=createFitController();locatorProject.current=props.project.id;}
  let instance:GlobeMap|undefined,resize:ResizeObserver|undefined,scaleControl:ScaleControl|undefined;
  try{
   instance=new GlobeMap({container:element.current,style:globeStyle(props.project.view.basemap,{theme:current.current.theme||'light'}) as any,...globeCamera(props.project.view),minZoom:-1,maxZoom:23,maxPitch:85,canvasContextAttributes:{preserveDrawingBuffer:true,antialias:true},attributionControl:{compact:true}});map.current=instance;const owned=instance;
   const navigation=new GlobeNavigationControl();instance.addControl(navigation, 'top-right');
   scaleControl=new ScaleControl({unit:'metric',maxWidth:90});const scaleElement=scaleControl.onAdd(instance);(current.current.scaleTarget||document.createElement('span')).appendChild(scaleElement);scale.current={control:scaleControl,element:scaleElement};
   stable.current=new StableMapLayers({create:createLayer,update:updateLayer,attach:(value:any)=>{owned.addSource(value.id,value.source);for(const spec of value.specs){const vis=value.item.visible&&spec.layout?.visibility!=='none'?'visible':'none';owned.addLayer({...spec,layout:{...(spec.layout||{}),visibility:vis}},'gs-selection-fill');}if(value.elevated)owned.addLayer(value.elevated,'gs-selection-fill');if(value.legend)current.current.onRasterLegend?.(value.item.id,value.legendKey,value.legend);},detach:(value:any)=>{if(value.elevated&&owned.getLayer(value.elevated.id))owned.removeLayer(value.elevated.id);for(const spec of value.specs)if(owned.getLayer(spec.id))owned.removeLayer(spec.id);},dispose:(value:any)=>{if(owned.getSource(value.id))owned.removeSource(value.id);if(value.url)URL.revokeObjectURL(value.url);},onError:(message:string)=>{if(map.current===owned&&!abort.signal.aborted)current.current.onError(message);}});
   current.current.onRegisterExport?.(async()=>{const epoch=await gate.wait({signal:abort.signal});if(map.current!==owned)throw new Error('地图已切换');const blob=await mapPng(owned,{signal:abort.signal});if(epoch!==gate.epoch)throw new Error('地图图层正在更新，请重试');return blob;});
   instance.once('style.load',()=>{if(abort.signal.aborted||map.current!==owned)return;owned.addSource('gs-selection',{type:'geojson',data:empty as any});for(const spec of vectorSpecs('gs-selection',{color:'#38bdf8',outline:'#0284c7',width:3,point_radius:8,opacity:.55} as any).filter((s:any)=>s.type!=='fill-extrusion'))owned.addLayer(spec as any);owned.addSource('gs-draft',{type:'geojson',data:empty as any});for(const spec of vectorSpecs('gs-draft',draftStyle).filter((s:any)=>s.type!=='fill-extrusion'))owned.addLayer(spec as any);scope.current.ready=true;syncTerrain();navigation.setReady(true);setReady(true);syncDraft();requestSync();gate.markReady();});
   instance.on('moveend',(event:any)=>{if(abort.signal.aborted||event?._gsResize)return;const camera=projectCamera(owned);current.current.onView(camera.center,camera.zoom,{bearing:camera.bearing,pitch:camera.pitch});});
   instance.on('mousemove',event=>{
     const coordText=`${canonicalLongitude(event.lngLat.lng).toFixed(6)}°, ${event.lngLat.lat.toFixed(6)}°`;
     let elevText='';
     if(scope.current?.terrainKey&&typeof (owned as any).queryTerrainElevation==='function'){
       const view=current.current.project.view;
       const exag=view.vertical_exaggeration??1;
       const base=view.elevation_base??0;
       const raw=(owned as any).queryTerrainElevation(event.lngLat);
       if(exag>0&&typeof raw==='number'&&Number.isFinite(raw)){
         elevText=` · 高程 ${(raw/exag+base).toFixed(1)} m`;
       }
     }
     current.current.onCoordinates?.(coordText+elevText);
   });
   owned.on('mouseout',()=>current.current.onCoordinates?.(''));
   function identify(point:any){
    let nearest:any=null;
    for(const {value} of stable.current?.records.values()||[]){
      const hit=value.elevated?.pick(point);
      if(hit&&(!nearest||hit.depth<nearest.depth))nearest={...hit,layerId:value.item.id};
    }
    if(nearest)return {layerId:nearest.layerId,index:nearest.index};
    const layers=new Map<string,string>();
    for(const value of stable.current?.records.values()||[]){
     if(value.value.source.type==='geojson'&&value.value.item.visible){
      for(const spec of value.value.specs){
        if(spec.layout?.visibility==='none')continue;
        layers.set(spec.id,value.value.item.id);
      }
     }
    }
    const feature=layers.size?owned.queryRenderedFeatures(point,{layers:[...layers.keys()]})[0]:undefined;
    const layerId=feature&&layers.get(feature.layer.id);
    return layerId&&typeof feature.id==='number'?{layerId,index:feature.id}:null;
   }
   instance.on('click',event=>{
    const props=current.current;
    if(props.onDrawPoint){props.onDrawPoint([canonicalLongitude(event.lngLat.lng),event.lngLat.lat]);return;}
    if(measuringRef.current){
      const xy:[number,number]=[canonicalLongitude(event.lngLat.lng),event.lngLat.lat];
      setPoints(old=>old.length===1?[old[0],xy]:[xy]);return;
    }
    const hit=identify(event.point);
    props.onSelectFeatures?.(hit?[hit]:[],Boolean(event.originalEvent?.shiftKey));
    props.onIdentify(hit?{__gsFeatureSelection:true}:null);
   });
   instance.on('contextmenu',event=>{
    if(current.current.onDrawPoint)return;
    event.originalEvent.preventDefault();
    const hit=identify(event.point);
    current.current.onMapContext?.({x:event.originalEvent.clientX,y:event.originalEvent.clientY,hits:hit?[hit]:[]});
   });
   let tileErrorReported=false;instance.on('error',event=>{if(abort.signal.aborted||tileErrorReported)return;tileErrorReported=true;const message=event.error?.message||'请检查网络或切换空白底图';current.current.onError(message.includes('/api/geospace/wms?')?'WMS地图瓦片载入失败，请在“数据 → GeoServer / WMS”中刷新或重新连接服务。':'三维地图资源载入失败：'+message);});
   let lastWidth=element.current.clientWidth,lastHeight=element.current.clientHeight;
   resize=new ResizeObserver(()=>{
    const el=element.current;
    if(!el||abort.signal.aborted)return;
    const width=el.clientWidth,height=el.clientHeight;
    if(width<=0||height<=0||(width===lastWidth&&height===lastHeight))return;
    lastWidth=width;lastHeight=height;
    owned.resize({_gsResize:true} as any);
    if(scope.current?.ready&&typeof (owned as any).redraw==='function')(owned as any).redraw();
   });
   resize.observe(element.current);
  }catch(error:any){gate.run(Promise.reject(error));gate.markReady();current.current.onError('三维地图初始化失败：'+error.message+'。请切回二维地图并检查 WebGL 支持。');}
  return()=>{abort.abort();gate.close();scope.current=null;stable.current?.close();stable.current=null;resize?.disconnect();scaleControl?.onRemove();scale.current=null;current.current.onRegisterExport?.(null);instance?.remove();map.current=null;releaseWorker();};
 },[props.project.id,props.project.view.basemap]);
 useEffect(()=>{
  const instance=map.current;
  if(!instance||!ready||!scope.current?.ready)return;
  if(typeof (instance as any).isStyleLoaded==='function'&&!(instance as any).isStyleLoaded())return;
  const effectiveTheme=props.theme||'light';
  (instance as any).setSky?.(globeSky(props.project.view.basemap,effectiveTheme));
  if(props.project.view.basemap==='blank'){
   const colors=blankGlobeColors(effectiveTheme);
   if(instance.getLayer('ground'))instance.setPaintProperty('ground','background-color',colors.ground);
   if(instance.getLayer('world-coastline'))instance.setPaintProperty('world-coastline','line-color',colors.coastline);
   if(instance.getLayer('world-borders'))instance.setPaintProperty('world-borders','line-color',colors.border);
  }
 },[props.theme,props.project.view.basemap,ready]);
 useEffect(()=>{syncTerrain();},[props.project.view.terrain_source,props.project.view.vertical_exaggeration,props.project.view.elevation_base,props.project.view.elevation_clamp_base,props.project.layers,props.contents,ready]);
 // A separate DEM source keeps hillshade tile lifetime independent of terrain.
 useEffect(()=>{
  const instance=map.current;
  if(!instance||!ready||!scope.current?.ready||!shade||!terrain)return;
  const source=tileSource(props.project.id,terrain,props.contents[terrain.id]);
  instance.addSource('gs-shade-source',source as any);
  instance.addLayer({id:'gs-shade',type:'hillshade',source:'gs-shade-source',paint:{
   'hillshade-exaggeration':.38,'hillshade-shadow-color':'#172e48','hillshade-highlight-color':'#fff9e4',
   'hillshade-illumination-anchor':'map','hillshade-illumination-direction':315
  }},'gs-selection-fill');
  return ()=>{
   if(map.current!==instance)return;
   if(instance.getLayer('gs-shade'))instance.removeLayer('gs-shade');
   if(instance.getSource('gs-shade-source'))instance.removeSource('gs-shade-source');
  };
 },[ready,shade,terrain?.id,terrain?.resource.version,props.project.view.basemap,props.project.id]);
 useEffect(()=>{
   const instance=map.current;
   if(!ready||!shade||!instance?.getLayer('gs-shade'))return;
   const light=solarLight(props.project.view.center[1],sun.day,sun.hour);
   instance.setPaintProperty('gs-shade','hillshade-illumination-direction',sun.enabled?light.azimuth:315);
   instance.setPaintProperty('gs-shade','hillshade-exaggeration',sun.enabled?light.strength:.38);
 },[sun,shade,ready,terrain?.id,terrain?.resource.version,props.project.view.center[1]]);
 useEffect(()=>{setPoints([]);setMeasuring(false);},[terrain?.id,props.project.id,props.onDrawPoint,props.featureEdit]);
 useEffect(()=>{
   setProfile(undefined);
   if(!measuring||!terrain||points.length!==2)return;
   const abort=new AbortController();
   api('POST','/v1/projects/'+props.project.id+'/layers/'+terrain.id+'/profile',{start:points[0],end:points[1]},abort.signal)
     .then(data=>{if(!abort.signal.aborted)setProfile(data);})
     .catch(e=>{if(!abort.signal.aborted)current.current.onError(e.message);});
   return ()=>abort.abort();
 },[measuring,points,terrain?.id,props.project.id]);
 useEffect(()=>{
   const instance=map.current;
   if(!ready||!instance||!measuring||!points.length)return;
   const geometry=points.length===1?{type:'Point',coordinates:points[0]}:{type:'LineString',coordinates:profile?.points||points};
   instance.addSource('gs-profile',{type:'geojson',data:geometry as any});
   instance.addLayer(points.length===1?{id:'gs-profile',type:'circle',source:'gs-profile',paint:{'circle-radius':5,'circle-color':'#ff5e34'}}:
    {id:'gs-profile',type:'line',source:'gs-profile',paint:{'line-width':3,'line-color':'#ff5e34'}});
   return ()=>{if(map.current===instance&&instance.getLayer('gs-profile')){instance.removeLayer('gs-profile');instance.removeSource('gs-profile');}};
 },[points,profile,ready,measuring]);
 const featureHeightFactor=props.project.view.vertical_exaggeration??1;
 const featureElevationBase=props.project.view.elevation_base??0;
 const featureClampBase=Boolean(props.project.view.elevation_clamp_base);
 useEffect(()=>{
  const instance=map.current;
  if(!instance||!stable.current)return;
  let changed=false;
  const view=current.current.project.view;
  for(const {value} of stable.current.records.values()){
    if(value.elevated){
      const ext=value.item?.style?.extrusion;
      if(value.geojson&&ext?.enabled&&ext.mode==='curtain'&&ext.use_scene_base&&value.elevated.elevationBase!==featureElevationBase){
        value.elevated.replaceMesh(splitElevated(value.geojson,{factor:featureHeightFactor,base:featureElevationBase,clampBase:featureClampBase,extrusion:ext}));
        changed=true;
      }
      if(value.elevated.exaggeration!==featureHeightFactor||value.elevated.elevationBase!==featureElevationBase||value.elevated.clampBase!==featureClampBase){
        value.elevated.exaggeration=featureHeightFactor;
        value.elevated.elevationBase=featureElevationBase;
        value.elevated.clampBase=featureClampBase;
        changed=true;
      }
    }
    if(value.source.type==='geojson'&&value.item.style?.extrusion?.enabled){
      const nextSpecs=vectorSpecs(value.id,value.item.style,value.classification,view);
      const extSpec=nextSpecs.find((s:any)=>s.type==='fill-extrusion');
      if(extSpec&&instance.getLayer(extSpec.id)){
        instance.setPaintProperty(extSpec.id,'fill-extrusion-base',extSpec.paint['fill-extrusion-base']);
        instance.setPaintProperty(extSpec.id,'fill-extrusion-height',extSpec.paint['fill-extrusion-height']);
        changed=true;
      }
    }
  }
  if(changed)instance.triggerRepaint();
 },[featureHeightFactor,featureElevationBase,featureClampBase]);
 useEffect(()=>{requestSync();},[props.project.layers,props.contents]);
 useEffect(()=>{if(props.scaleTarget&&scale.current)props.scaleTarget.appendChild(scale.current.element);},[props.scaleTarget]);
 useEffect(()=>{
  const instance=map.current;
  if(!props.controlled||!instance||!ready)return;
  const target=props.project.view,own=projectCamera(instance);
  if(Math.abs(target.zoom-own.zoom)>1e-5||Math.abs(target.bearing-own.bearing)>1e-5||Math.abs(target.pitch-own.pitch)>1e-5||
    target.center.some((v,i)=>Math.abs(v-own.center[i])>1e-6))instance.jumpTo(globeCamera(target) as any,{_gsResize:true});
 },[props.controlled,props.project.view.center[0],props.project.view.center[1],props.project.view.zoom,props.project.view.bearing,props.project.view.pitch]);
 useEffect(()=>{fitCurrent();},[props.fit,props.contents,ready]);
 useEffect(()=>{syncSelection();},[props.selection,props.contents,ready]);
 const drawing=Boolean(props.onDrawPoint);
 useEffect(()=>{syncDraft();},[props.draft,drawing,ready]);
 useEffect(()=>{
  if(props.visible===false)return;
  const frame=window.requestAnimationFrame(()=>{
    if(element.current?.clientWidth&&element.current?.clientHeight)map.current?.resize({_gsResize:true} as any);
    fitCurrent();
  });
  return()=>window.cancelAnimationFrame(frame);
 },[props.visible]);
 useEffect(()=>{
  if(!props.selectionFit||!map.current||!ready)return;
  const bounds=[Infinity,Infinity,-Infinity,-Infinity];
  function visit(coordinates:any){
   if(!Array.isArray(coordinates))return;
   if(Number.isFinite(coordinates[0])&&Number.isFinite(coordinates[1])){
    const [x,y]=coordinates;
    bounds[0]=Math.min(bounds[0],x);bounds[1]=Math.min(bounds[1],y);
    bounds[2]=Math.max(bounds[2],x);bounds[3]=Math.max(bounds[3],y);
   }else coordinates.forEach(visit);
  }
  function visitGeometry(geometry:any){
   if(geometry?.type==='GeometryCollection')geometry.geometries.forEach(visitGeometry);
   else visit(geometry?.coordinates);
  }
  for(const hit of current.current.selection||[])visitGeometry(current.current.contents[hit.layerId]?.geojson?.features?.[hit.index]?.geometry);
  if(bounds.every(Number.isFinite))map.current.fitBounds([[bounds[0],Math.max(-85,Math.min(85,bounds[1]))],[bounds[2],Math.max(-85,Math.min(85,bounds[3]))]],{padding:30,maxZoom:16,duration:250});
 },[props.selectionFit,ready]);
 return <><div className="gs-map gs-globe" ref={element} aria-label="三维 GIS 地球"/>
  {ready&&map.current&&<SceneControls openLab={()=>setLab(true)} map={map.current} points={points} path={terrain?'/v1/projects/'+props.project.id+'/layers/'+terrain.id+'/scene-analysis':''} terrain={terrain?.name} exaggeration={featureHeightFactor}
   unavailable={!!props.project.view.terrain_source&&!['none','auto'].includes(props.project.view.terrain_source)}
   sun={sun} onSun={setSun} shade={shade} onShade={setShade}
   measure={measuring} disabled={!!props.onDrawPoint||!!props.featureEdit} count={points.length} profile={profile}
   onMeasure={value=>{setMeasuring(value);setPoints([]);}}/>}
  {lab&&<SceneLab project={props.project} contents={props.contents} close={()=>setLab(false)}/> } </>;
}
