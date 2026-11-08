/** Three vetted WASI mappings, fixed virtual paths; never user-provided CLI/URLs. */
import {initTools,runTool} from 'geolibre-wasm/tools';
import {wasmContract as contract} from './contract.mjs';
import {prepareOperations,finishOperations} from './operations.mjs';
const encoder=new TextEncoder(),decoder=new TextDecoder();
export async function executeWasm(job,wasmBytes){
  if(prepareOperations(job).id!==contract.id)throw new Error('此工具不属于 WASM 引擎');
  const source=job.collections.source.features;
  if(!source.length)return finishOperations(job,[]);
  if(!(wasmBytes instanceof Uint8Array)||wasmBytes.byteLength!==contract.asset.bytes)throw new Error('WASM 引擎资源不完整，请重试');
  await initTools(wasmBytes);
  // Isolate JSON attributes from native writers; restore from exact source tags.
  const input={type:'FeatureCollection',features:source.map((f,i)=>({type:'Feature',geometry:f.geometry,properties:{__gs_i:i}}))};
  const args=['--input=/work/input.geojson','--output=/work/out.geojson'];
  if(job.tool_id==='vector.explode')args.push('--exclude_holes=true');
  else if(job.tool_id==='vector.simplify_degrees')args.push('--tolerance='+(job.input.tolerance_degrees??0.0001));
  else if(job.tool_id==='vector.vertices')args.push('--point_location=ALL');
  else args.push('--individual_feature_hulls=false');
  const result=await runTool(contract.native_tools[job.tool_id],{args,input:{'input.geojson':encoder.encode(JSON.stringify(input))}});
  const raw=result.files['out.geojson'];
  if(result.exitCode!==0||!raw)throw new Error('WASM 算法无法处理此数据，请核对几何类型与拓扑');
  if(raw.byteLength>contract.limits.output_bytes)throw new Error('WASM 结果超过浏览器上限');
  const output=JSON.parse(decoder.decode(raw));
  if(output.type!=='FeatureCollection'||!Array.isArray(output.features)||output.features.length>contract.limits.features)throw new Error('WASM 算法返回无效成果');
  let features;
  if(['vector.simplify_degrees','vector.vertices'].includes(job.tool_id)){
    const grouped=new Map();
    for(const feature of output.features){
      const index=feature.properties?.__gs_i;
      if(!Number.isInteger(index)||index<0||index>=source.length)throw new Error('WASM 结果缺少有效来源');
      if(!grouped.has(index))grouped.set(index,[]);grouped.get(index).push(feature.geometry);
    }
    let restoredBytes=0;
    features=source.flatMap((feature,index)=>{
      const parts=grouped.get(index)||[];
      const count=job.tool_id==='vector.simplify_degrees'?1:(feature.geometry.type==='LineString'?feature.geometry.coordinates:feature.geometry.coordinates.flat()).length;
      restoredBytes+=encoder.encode(JSON.stringify(feature.properties??null)).byteLength*count;
      if(restoredBytes>contract.limits.output_bytes)throw new Error('保留属性后的结果超过浏览器 8 MiB 上限');
      if(parts.length!==count)throw new Error('WASM 结果数量不符合来源');
      return parts.map((geometry,vertex_index)=>{
        // GeoLibre 1.5.9 writes simplified multipart lines as a line-only collection.
        if(job.tool_id==='vector.simplify_degrees'&&feature.geometry.type==='MultiLineString'&&geometry.type==='GeometryCollection'&&geometry.geometries?.every(part=>part.type==='LineString'))geometry={type:'MultiLineString',coordinates:geometry.geometries.map(part=>part.coordinates)};
        if(!(job.tool_id==='vector.simplify_degrees'?['LineString','MultiLineString']:['Point']).includes(geometry.type))throw new Error('WASM 结果几何类型不符合契约');
        const copy=structuredClone(feature);delete copy.bbox;return {...copy,geometry,provenance:{source_index:index,source_id:feature.id??null,...(job.tool_id==='vector.vertices'?{vertex_index,vertex_count:parts.length}:{})}};
      });
    });
  }else if(job.tool_id==='vector.explode'){
    const grouped=new Map();
    for(const f of output.features){
      const index=f.properties?.__gs_i;
      if(!Number.isInteger(index)||index<0||index>=source.length||!['Point','LineString','Polygon'].includes(f.geometry?.type))throw new Error('WASM 拆分结果缺少有效来源');
      if(!grouped.has(index))grouped.set(index,[]);grouped.get(index).push(f.geometry);
    }
    features=source.flatMap((f,i)=>{
      const parts=grouped.get(i)||[];
      const expected=f.geometry.type.startsWith('Multi')?f.geometry.coordinates.length:1;
      if(parts.length!==expected)throw new Error('WASM 拆分部件数量与来源不一致');
      return parts.map((geometry,split_index)=>{const copy=structuredClone(f);delete copy.bbox;return {...copy,geometry,provenance:{source_index:i,source_id:f.id??null,split_index,split_count:parts.length}};});
    });
  }else{
    if(output.features.length!==1||output.features[0].geometry?.type!=='Polygon')throw new Error('WASM 包围结果不是有效的单个面');
    features=[{type:'Feature',geometry:output.features[0].geometry,properties:null,provenance:{source_indices:source.map((_,i)=>i)}}];
  }
  return finishOperations(job,features);
}
