import proj4 from 'proj4';
import {gridError,rasterRef,resourceKey} from './rasterGridForm.mjs';
export const roadRates={motorway:.06,motorway_link:.06,trunk:.09,trunk_link:.09,primary:.09,primary_link:.09,secondary:.09,secondary_link:.09,tertiary:.09,tertiary_link:.09};
export function metricGridDefaults(bounds){
  if(!Array.isArray(bounds)||bounds.length!==4)return {crs:'',bounds:['','','',''],cell_size:100};
  const lon=(bounds[0]+bounds[2])/2,lat=(bounds[1]+bounds[3])/2;
  const zone=Math.min(60,Math.max(1,Math.floor((lon+180)/6)+1));
  const projection=`+proj=utm +zone=${zone} ${lat<0?'+south ':''}+datum=WGS84 +units=m +no_defs`;
  const corners=[[bounds[0],bounds[1]],[bounds[0],bounds[3]],[bounds[2],bounds[1]],[bounds[2],bounds[3]]].map(p=>proj4('EPSG:4326',projection,p));
  return {crs:'EPSG:'+((lat<0?32700:32600)+zone),cell_size:100,bounds:[Math.floor((Math.min(...corners.map(p=>p[0]))-1500)/100)*100,Math.floor((Math.min(...corners.map(p=>p[1]))-1500)/100)*100,Math.ceil((Math.max(...corners.map(p=>p[0]))+1500)/100)*100,Math.ceil((Math.max(...corners.map(p=>p[1]))+1500)/100)*100]};
}
export function densityCostError(id,values,project,contents){
  const layer=project.layers.find(l=>resourceKey(l.resource)===resourceKey(values.source));
  const types=layer?contents[layer.id]?.descriptor?.geometry_types:undefined;
  const allowed=id==='raster.road_cost'?['LineString','MultiLineString']:['Point','MultiPoint'];
  if(!layer||!types||!types.length||types.some(t=>!allowed.includes(t)))return '请选择有效的'+(id==='raster.road_cost'?'道路线':'设施点')+'图层';
  if(id==='raster.road_cost'){
    if((values.overlays||[]).length>7)return '最多选择 7 个其他道路批次';
    const refs=[values.source,...(values.overlays||[])];
    if(new Set(refs.map(resourceKey)).size!==refs.length)return '道路批次不能重复';
    if(refs.some(ref=>!project.layers.some(l=>resourceKey(l.resource)===resourceKey(ref)&&contents[l.id]?.descriptor?.geometry_types?.every(t=>['LineString','MultiLineString'].includes(t)))))return '其他道路批次已失效';
  }
  if(id==='raster.cost_distance'){
    if(!project.layers.some(l=>resourceKey(l.resource)===resourceKey(values.cost)&&contents[l.id]?.kind==='raster'))return '请选择有效的阻力栅格';
    if(!Number.isInteger(values.band)||values.band<1)return '请选择有效波段';
    if(values.maximum_cost!==undefined&&(!Number.isFinite(values.maximum_cost)||values.maximum_cost<=0))return '最大成本需要正数';
  }else{
    if(values.reference){if(!project.layers.some(l=>resourceKey(l.resource)===resourceKey(values.reference)&&contents[l.id]?.kind==='raster'))return '参考栅格已失效';}
    else {const error=gridError(values.grid);if(error)return error;if(['EPSG:4326','EPSG:4490'].includes(values.grid.crs))return '请选择以米为单位的投影网格';}
    if(id==='raster.kernel_density'&&(!Number.isFinite(values.radius)||values.radius<=0||values.radius>100000))return '搜索半径需在 0–100000 米之间';
    if(id==='raster.road_cost'){
      if(!Number.isFinite(values.background_cost)||values.background_cost<=0||!Number.isFinite(values.road_cost)||values.road_cost<=0||values.road_cost>values.background_cost)return '道路阻力需要正数且不高于非道路阻力';
      if(Object.values(values.class_costs||{}).some(v=>!Number.isFinite(v)||v<=0||v>values.background_cost))return '分类阻力需要正数且不高于非道路阻力';
    }
  }
  return '';
}
