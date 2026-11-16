import proj4 from 'proj4';
import GeoJSONReader from 'jsts/org/locationtech/jts/io/GeoJSONReader.js';
import RelateOp from 'jsts/org/locationtech/jts/operation/relate/RelateOp.js';
import DistanceOp from 'jsts/org/locationtech/jts/operation/distance/DistanceOp.js';
import IsValidOp from 'jsts/org/locationtech/jts/operation/valid/IsValidOp.js';
import STRtree from 'jsts/org/locationtech/jts/index/strtree/STRtree.js';
import Envelope from 'jsts/org/locationtech/jts/geom/Envelope.js';
import {validateCollection,coordinates} from './vector.mjs';
import {spatialRelationships} from './spatial-relations.mjs';

const reader=new GeoJSONReader();
const fail=message=>{throw new Error(message);};
const MAX_PAIRS=1000000;
function entries(collection,indices,budget) {
  if(collection?.type!=='FeatureCollection'||!Array.isArray(collection.features))fail('需要已加载的矢量要素集合');
  if(collection.features.length>10000)fail('按位置选取每个图层最多 10000 个要素');
  let chosen=null;
  if(indices!=null){
    if(!Array.isArray(indices)||indices.some(index=>!Number.isInteger(index)||index<0||index>=collection.features.length))fail('来源选择索引已失效，请重新选择');
    chosen=new Set(indices);
  }
  const rows=collection.features.flatMap((feature,index)=>(!chosen||chosen.has(index))&&feature?.geometry!=null?[{index,feature}]:[]);
  validateCollection({...collection,features:rows.map(row=>row.feature)},budget);
  for(const row of rows){
    const geometry=row.feature.geometry,c=geometry.coordinates;
    const paths=geometry.type==='LineString'?[c]:['Polygon','MultiLineString'].includes(geometry.type)?c:geometry.type==='MultiPolygon'?c.flat():[];
    if(paths.some(path=>path.some((p,i)=>i>0&&Math.abs(p[0]-path[i-1][0])>180)))fail('暂不支持跨日期变更线的线或面，请先拆分几何');
  }
  return {rows,skipped:(chosen?chosen.size:collection.features.length)-rows.length};
}
function metricContext(rows) {
  let west=Infinity,east=-Infinity,south=Infinity,north=-Infinity;
  for(const row of rows)coordinates(row.feature.geometry.coordinates,p=>{west=Math.min(west,p[0]);east=Math.max(east,p[0]);south=Math.min(south,p[1]);north=Math.max(north,p[1]);});
  if(south< -80||north>84||east-west>5||north-south>5||south<0&&north>=0)fail('距离选取要求同一半球、纬度 -80～84°，经纬度跨度各不超过 5°；请缩小分析范围');
  // One common UTM projection also handles neighbouring native UTM zones.
  const zone=Math.min(60,Math.floor(((west+east)/2+180)/6)+1),crs='EPSG:'+((south>=0?32600:32700)+zone);
  const projection=`+proj=utm +zone=${zone} ${south<0?'+south ':''}+datum=WGS84 +units=m +no_defs`;
  return {crs,forward:p=>proj4('EPSG:4326',projection,p.slice(0,2))};
}
function mapped(geometry,forward) {
  const map=value=>typeof value[0]==='number'?forward(value):value.map(map);
  return {type:geometry.type,coordinates:map(geometry.coordinates)};
}
export function executeSpatialSelection(job) {
  const {target,selecting,relationship,selectingIndices=null,sameLayer=false,excludeSelf=false}=job;
  if(!spatialRelationships.some(([value])=>value===relationship))fail('不支持的空间关系');
  const distanceMode=relationship==='within_distance';
  let metres=0;
  if(distanceMode){
    if(!['m','km'].includes(job.unit)||typeof job.distance!=='number'||!Number.isFinite(job.distance)||job.distance<0)fail('距离必须为非负数，单位为米或千米');
    metres=job.distance*(job.unit==='km'?1000:1);
    if(metres>1000000)fail('距离最多 1000 千米');
  }
  if(new TextEncoder().encode(JSON.stringify({target,selecting})).byteLength>8388608)fail('几何数据超过浏览器 8 MiB 上限，请减少输入');
  const budget={vertices:0},left=entries(target,null,budget),right=entries(selecting,selectingIndices,budget);
  const result={indices:[],eligible_indices:left.rows.map(row=>row.index),target_count:left.rows.length,selecting_count:right.rows.length,skipped_target:left.skipped,skipped_selecting:right.skipped,pairs_checked:0,calculation_crs:null,distance_m:distanceMode?metres:null};
  if(!left.rows.length||!right.rows.length)return result;
  const metric=distanceMode?metricContext([...left.rows,...right.rows]):null;
  result.calculation_crs=metric?.crs||'EPSG:4326';
  const prepare=row=>{
    const original=reader.read(row.feature.geometry),geometry=metric?reader.read(mapped(row.feature.geometry,metric.forward)):original;
    if(!IsValidOp.isValid(geometry))fail('投影后几何无效，请先修复');
    return {index:row.index,original,geometry};
  };
  const index=new STRtree(),originalIndex=metric?new STRtree():null;
  for(const row of right.rows){const item=prepare(row);index.insert(item.geometry.getEnvelopeInternal(),item);originalIndex?.insert(item.original.getEnvelopeInternal(),item);}
  for(const row of left.rows){
    const input=prepare(row),envelope=new Envelope(input.geometry.getEnvelopeInternal());
    if(distanceMode)envelope.expandBy(metres+1e-7);
    const candidates=new Set(),append=list=>{for(let i=0;i<list.size();i++)candidates.add(list.get(i));};
    append(index.query(envelope));
    // Projection bends edges: preserve exact source topology even where the
    // projected chords have different intermediate vertices.
    if(originalIndex)append(originalIndex.query(input.original.getEnvelopeInternal()));
    for(const other of candidates){
      if(sameLayer&&excludeSelf&&input.index===other.index)continue;
      if(++result.pairs_checked>MAX_PAIRS)fail('空间候选比较超过 100 万次，请缩小来源选择范围');
      const a=input.geometry,b=other.geometry;
      const matched=relationship==='intersects'?RelateOp.intersects(a,b)
        :relationship==='contains'?RelateOp.covers(a,b)
        :relationship==='within'?RelateOp.covers(b,a)
        :relationship==='contains_clementini'?RelateOp.contains(a,b)
        :relationship==='within_clementini'?RelateOp.contains(b,a)
        :relationship==='touches'?RelateOp.touches(a,b)
        :relationship==='overlaps'?RelateOp.overlaps(a,b)
        :relationship==='equals'?RelateOp.equalsTopo(a,b)
        :RelateOp.intersects(input.original,other.original)||metres>0&&DistanceOp.isWithinDistance(a,b,metres+1e-7);
      if(matched){result.indices.push(row.index);break;}
    }
  }
  return result;
}
