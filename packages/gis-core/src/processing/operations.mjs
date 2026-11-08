/** Common 2D contracts; JSTS calculations preserve full JSON attributes. */
import GeoJSONReader from 'jsts/org/locationtech/jts/io/GeoJSONReader.js';
import GeoJSONWriter from 'jsts/org/locationtech/jts/io/GeoJSONWriter.js';
import UnaryUnionOp from 'jsts/org/locationtech/jts/operation/union/UnaryUnionOp.js';
import OverlayOp from 'jsts/org/locationtech/jts/operation/overlay/OverlayOp.js';
import Centroid from 'jsts/org/locationtech/jts/algorithm/Centroid.js';
import Orientation from 'jsts/org/locationtech/jts/algorithm/Orientation.js';
import {validateCollection,coordinates} from './vector.mjs';
import {contractFor,sourceSlots} from './contract.mjs';
const reader=new GeoJSONReader(),writer=new GeoJSONWriter();
const polygonTypes=new Set(['Polygon','MultiPolygon']);
const bytes=value=>new TextEncoder().encode(JSON.stringify(value)).byteLength;
export function prepareOperations(job) {
  const {tool_id,tool_version,input,collections}=job, contract=contractFor({id:tool_id,version:tool_version});
  if(!contract || !['vector.centroid','vector.convex_hull','vector.envelope','vector.explode','vector.dissolve','vector.difference','vector.simplify_degrees','vector.vertices'].includes(tool_id)) throw new Error('浏览器引擎不支持此工具版本');
  const slots=sourceSlots({id:tool_id});
  if(!input||Object.keys(input).some(key=>!slots.includes(key)&&!(tool_id==='vector.simplify_degrees'&&key==='tolerance_degrees'))||!collections||Object.keys(collections).length!==slots.length)throw new Error('缺少或多余的输入图层');
  if(bytes(collections)>contract.limits.input_bytes)throw new Error('输入超过浏览器 8 MiB 上限');
  if(tool_id==='vector.simplify_degrees'&&(typeof (input.tolerance_degrees??0.0001)!=='number'||!Number.isFinite(input.tolerance_degrees??0.0001)||(input.tolerance_degrees??0.0001)<=0||(input.tolerance_degrees??0.0001)>1))throw new Error('简化容差须为 0～1 度之间的正数');
  const budget={vertices:0};
  for(const slot of slots){
    const ref=input[slot];
    if(!ref||!['dataset','artifact'].includes(ref.kind)||typeof ref.id!=='string'||!ref.id.length||ref.id.length>128||Object.keys(ref).some(k=>!['id','kind'].includes(k)))throw new Error('需要合法的矢量数据引用');
    validateCollection(collections[slot],budget);
    for(const f of collections[slot].features){
      coordinates(f.geometry.coordinates,p=>{if(p.length!==2)throw new Error('此工具仅支持二维坐标，请先处理高程');});
      if(['vector.simplify_degrees','vector.vertices'].includes(tool_id)&&!['LineString','MultiLineString'].includes(f.geometry.type))throw new Error('请选择二维线图层');
      if(['vector.dissolve','vector.difference'].includes(tool_id)&&!polygonTypes.has(f.geometry.type))throw new Error('融合与差集只支持面或多部件面图层');
    }
  }
  if(collections.source.features.length&&['vector.convex_hull','vector.envelope'].includes(tool_id)){
    const points=collections.source.features.flatMap(f=>reader.read(f.geometry).getCoordinates());
    if(tool_id==='vector.convex_hull'){
      const a=points[0],b=points.find(p=>p.x!==a.x||p.y!==a.y);
      if(!b||!points.some(p=>Orientation.index(a,b,p)!==0))throw new Error('凸包至少需要三个不共线的点，当前输入不能形成面');
    }else{
      let w=Infinity,e=-Infinity,s=Infinity,n=-Infinity;
      for(const p of points){w=Math.min(w,p.x);e=Math.max(e,p.x);s=Math.min(s,p.y);n=Math.max(n,p.y);}
      if(!(w<e&&s<n))throw new Error('外包矩形要求图层经纬度范围都有正跨度');
    }
  }
  return contract;
}
export function finishOperations(job,features){
  const result={type:'FeatureCollection',features,metadata:{...(job.tool_id==='vector.simplify_degrees'?{tolerance_degrees:job.input.tolerance_degrees??0.0001}:{}),operation:job.tool_id.slice(7),source_count:job.collections.source.features.length,matched_count:features.length,output_crs:'EPSG:4326',calculation_crs:'EPSG:4326',...(job.tool_id==='vector.difference'?{mask_count:job.collections.mask.features.length,mask_dissolved:true}:{})}};
  validateCollection(result);
  if(bytes(result)>contractFor({id:job.tool_id,version:job.tool_version}).limits.output_bytes)throw new Error('结果超过浏览器 8 MiB 上限');
  return result;
}
function union(features){return UnaryUnionOp.union(reader.read({type:'GeometryCollection',geometries:features.map(f=>f.geometry)}));}
export function executeOperations(job){
  const engine=prepareOperations(job);
  if(engine.id!=='browser-jsts')throw new Error('此工具需要 WASM 引擎');
  const source=job.collections.source.features,features=[];
  if(job.tool_id==='vector.dissolve'){
    if(source.length)features.push({type:'Feature',geometry:writer.write(union(source)),properties:null,provenance:{source_indices:source.map((_,i)=>i)}});
  }else{
    const mask=job.tool_id==='vector.difference'&&job.collections.mask.features.length?union(job.collections.mask.features):null;
    for(const [i,f] of source.entries()){
      let geometry;
      if(job.tool_id==='vector.centroid'){
        const p=Centroid.getCentroid(reader.read(f.geometry));geometry={type:'Point',coordinates:[p.x,p.y]};
      }else if(mask){
        const g=OverlayOp.difference(reader.read(f.geometry),mask);if(g.isEmpty())continue;geometry=writer.write(g);
      }else geometry=structuredClone(f.geometry);
      const copy=structuredClone(f);delete copy.bbox;
      features.push({...copy,geometry,provenance:{source_index:i,source_id:f.id??null}});
    }
  }
  return finishOperations(job,features);
}
