import {classificationExpression} from './vectorClassification.mjs';
import {worldBordersGeoJson} from './worldBordersData.mjs';

export const SATELLITE_TILE_URL='https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
export const SATELLITE_ATTRIBUTION='Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community';
export const GLOBE_PROJECTION_TYPE=['interpolate',['linear'],['zoom'],5,'vertical-perspective',7,'mercator'];

export function canonicalLongitude(value){return ((value+180)%360+360)%360-180;}
// Common project zoom uses 256px tiles; MapLibre uses 512px tiles.
export function globeCamera(view){return {center:view.center,zoom:view.zoom-1,bearing:view.bearing||0,pitch:view.pitch||0};}
export function projectCamera(map){const center=map.getCenter();return {center:[canonicalLongitude(center.lng),center.lat],zoom:Math.max(0,Math.min(24,map.getZoom()+1)),bearing:canonicalLongitude(map.getBearing()),pitch:map.getPitch()};}
export function rasterCorners(bounds){if(!Array.isArray(bounds)||bounds.length!==4||!bounds.every(Number.isFinite)||bounds[2]<=bounds[0]||bounds[3]<=bounds[1])throw new Error('栅格范围无效');return [[bounds[0],bounds[3]],[bounds[2],bounds[3]],[bounds[2],bounds[1]],[bounds[0],bounds[1]]];}
export function extrusionExpressions(extrusion,view=null){
  const exag=Math.max(0,Number(view?.vertical_exaggeration??1));
  const sceneBase=Number.isFinite(Number(view?.elevation_base))?Number(view.elevation_base):0;
  const rawBase=extrusion.base_mode==='field'&&extrusion.base_field
    ?['*',['coalesce',['to-number',['get',extrusion.base_field]],0],Number(extrusion.base_scale??1)]
    :Number(extrusion.base??0);
  const rawHeight=extrusion.height_mode==='field'&&extrusion.height_field
    ?['*',['coalesce',['to-number',['get',extrusion.height_field]],0],Number(extrusion.height_scale??1)]
    :Number(extrusion.height??50);
  const baseMeters=extrusion.use_scene_base?['-',rawBase,sceneBase]:rawBase;
  const clampedBase=['max',0,baseMeters];
  const verticalGradient=extrusion.vertical_gradient!==false;
  if(extrusion.mode==='to_top'){
    const topRaw=extrusion.use_scene_base?['-',rawHeight,sceneBase]:rawHeight;
    const topMeters=['max',clampedBase,topRaw];
    return {base:['*',clampedBase,exag],height:['*',topMeters,exag],verticalGradient};
  }
  if(extrusion.mode==='curtain'){
    const topRaw=extrusion.use_scene_base?['-',rawHeight,sceneBase]:rawHeight;
    return {base:0,height:['*',['max',0,topRaw],exag],verticalGradient};
  }
  return {base:['*',clampedBase,exag],height:['*',['+',clampedBase,['max',0,rawHeight]],exag],verticalGradient};
}
export function vectorSpecs(source,style,model=null,view=null){
 const color=classificationExpression(model)||style.color;
 const extruded=Boolean(style.extrusion?.enabled);
 const expr=extruded?extrusionExpressions(style.extrusion,view):{base:0,height:0,verticalGradient:true};
 return [
  {id:source+'-fill',type:'fill',source,filter:['==',['geometry-type'],'Polygon'],layout:{visibility:extruded?'none':'visible'},paint:{'fill-color':color,'fill-opacity':style.opacity*(model?1:0.5)}},
  {id:source+'-line',type:'line',source,filter:extruded?['==',['geometry-type'],'LineString']:['match',['geometry-type'],['LineString','Polygon'],true,false],paint:{'line-color':model?['case',['==',['geometry-type'],'LineString'],color,style.outline]:(style.line_color||style.outline),'line-width':style.width,'line-opacity':style.opacity}},
  {id:source+'-point',type:'circle',source,filter:['==',['geometry-type'],'Point'],paint:{'circle-radius':style.point_radius??5,'circle-color':style.point_color||color,'circle-opacity':style.opacity,'circle-stroke-color':style.outline,'circle-stroke-width':style.width,'circle-stroke-opacity':style.opacity}},
  {id:source+'-extrusion',type:'fill-extrusion',source,filter:['==',['geometry-type'],'Polygon'],layout:{visibility:extruded?'visible':'none'},paint:{'fill-extrusion-color':['case',['boolean',['feature-state','selected'],false],'#38bdf8',color],'fill-extrusion-opacity':style.opacity,'fill-extrusion-base':expr.base,'fill-extrusion-height':expr.height,'fill-extrusion-vertical-gradient':expr.verticalGradient}}
 ];
}
export function blankGlobeColors(theme='light'){
 const dark=theme==='dark';
 return {
  ground:dark?'#0b1526':'#f8fafc',
  coastline:dark?'#4b729c':'#94a3b8',
  border:dark?'#7dd3fc':'#475569',
 };
}
export function globeSky(basemap,theme='light'){
 if(basemap==='satellite'||theme==='dark'){
  return {'sky-color':'#050b18','horizon-color':'#2563eb','fog-color':'#1b3a66','atmosphere-blend':0.85};
 }
 return {'sky-color':'#edf3fa','horizon-color':'#c6d9ee','fog-color':'#d6e3f1','atmosphere-blend':1};
}
export function globeStyle(basemap,options={}){
 const isMercator=options.projection==='mercator';
 const projectionSpec={type:isMercator?'mercator':GLOBE_PROJECTION_TYPE};
 const dark=options.theme==='dark'||basemap==='satellite';
 const sky=isMercator?{}:{sky:globeSky(basemap,options.theme||'light')};
 if(basemap==='osm'){
  return {
   version:8,
   projection:projectionSpec,
   ...sky,
   sources:{osm:{type:'raster',tiles:['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],tileSize:256,attribution:'© OpenStreetMap contributors',maxzoom:19}},
   layers:[{id:'ground',type:'background',paint:{'background-color':'#eef0ed'}},{id:'osm',type:'raster',source:'osm',paint:{'raster-fade-duration':0}}]
  };
 }
 if(basemap==='satellite'){
  return {
   version:8,
   projection:projectionSpec,
   ...sky,
   sources:{satellite:{type:'raster',tiles:[SATELLITE_TILE_URL],tileSize:256,attribution:SATELLITE_ATTRIBUTION,maxzoom:19}},
   layers:[{id:'ground',type:'background',paint:{'background-color':'#081326'}},{id:'satellite',type:'raster',source:'satellite',paint:{'raster-fade-duration':0}}]
  };
 }
 const colors=blankGlobeColors(dark?'dark':'light');
 return {
  version:8,
  projection:projectionSpec,
  ...sky,
  sources:{'world-borders':{type:'geojson',data:worldBordersGeoJson()}},
  layers:[
   {id:'ground',type:'background',paint:{'background-color':colors.ground}},
   {id:'world-coastline',type:'line',source:'world-borders',filter:['==',['get','kind'],'coastline'],paint:{'line-color':colors.coastline,'line-width':0.9,'line-opacity':0.85}},
   {id:'world-borders',type:'line',source:'world-borders',filter:['==',['get','kind'],'border'],paint:{'line-color':colors.border,'line-width':1.2,'line-opacity':0.95}}
  ]
 };
}
