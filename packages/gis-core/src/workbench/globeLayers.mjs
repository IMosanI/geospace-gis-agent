import {classificationExpression} from './vectorClassification.mjs';
export function canonicalLongitude(value){return ((value+180)%360+360)%360-180;}
// Common project zoom uses 256px tiles; MapLibre uses 512px tiles.
export function globeCamera(view){return {center:view.center,zoom:view.zoom-1,bearing:view.bearing||0,pitch:view.pitch||0};}
export function projectCamera(map){const center=map.getCenter();return {center:[canonicalLongitude(center.lng),center.lat],zoom:Math.max(0,Math.min(24,map.getZoom()+1)),bearing:canonicalLongitude(map.getBearing()),pitch:map.getPitch()};}
export function rasterCorners(bounds){if(!Array.isArray(bounds)||bounds.length!==4||!bounds.every(Number.isFinite)||bounds[2]<=bounds[0]||bounds[3]<=bounds[1])throw new Error('栅格范围无效');return [[bounds[0],bounds[3]],[bounds[2],bounds[3]],[bounds[2],bounds[1]],[bounds[0],bounds[1]]];}
export function vectorSpecs(source,style,model=null){const color=classificationExpression(model)||style.color;return [
 {id:source+'-fill',type:'fill',source,filter:['==',['geometry-type'],'Polygon'],paint:{'fill-color':color,'fill-opacity':style.opacity}},
 {id:source+'-line',type:'line',source,filter:['match',['geometry-type'],['LineString','Polygon'],true,false],paint:{'line-color':model?['case',['==',['geometry-type'],'LineString'],color,style.outline]:(style.line_color||style.outline),'line-width':style.width,'line-opacity':style.opacity}},
 {id:source+'-point',type:'circle',source,filter:['==',['geometry-type'],'Point'],paint:{'circle-radius':style.point_radius??5,'circle-color':style.point_color||color,'circle-opacity':style.opacity,'circle-stroke-color':style.outline,'circle-stroke-width':style.width,'circle-stroke-opacity':style.opacity}}
];}
export function globeStyle(basemap){return {version:8,projection:{type:'globe'},sky:{'sky-color':'#edf3fa','horizon-color':'#c6d9ee','fog-color':'#d6e3f1','atmosphere-blend':1},sources:basemap==='osm'?{osm:{type:'raster',tiles:['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],tileSize:256,attribution:'© OpenStreetMap contributors',maxzoom:19}}:{},layers:[{id:'ground',type:'background',paint:{'background-color':'#eef0ed'}},...(basemap==='osm'?[{id:'osm',type:'raster',source:'osm',paint:{'raster-fade-duration':0}}]:[])]};}
