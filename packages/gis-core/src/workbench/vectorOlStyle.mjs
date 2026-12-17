import Style from 'ol/style/Style.js';
import Stroke from 'ol/style/Stroke.js';
import Fill from 'ol/style/Fill.js';
import CircleStyle from 'ol/style/Circle.js';
import {graduatedModel,classIndex} from './vectorClassification.mjs';

export function vectorOlStyle(item,geojson){
 const model=graduatedModel(geojson,item.style.classification);
 function make(color,line=false){return new Style({fill:new Fill({color:model?color:color+"80"}),stroke:new Stroke({color:line?color:(item.style.line_color||item.style.outline),width:item.style.width}),image:new CircleStyle({radius:item.style.point_radius??5,fill:new Fill({color:item.style.point_color||color}),stroke:new Stroke({color:item.style.outline,width:item.style.width})})});}
 if(!model)return make(item.style.color);
 const cache=new Map();
 return feature=>{
  const index=classIndex(model,feature.get(model.field)),line=['LineString','MultiLineString'].includes(feature.getGeometry()?.getType()),key=index+'|'+line;
  if(!cache.has(key))cache.set(key,make(index<0?model.missingColor:model.colors[index],line));
  return cache.get(key);
 };
}
