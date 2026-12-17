/** Host-neutral pixel kernels. Inputs are calibrated data, never map previews. */
import {rasterContract as contract} from './contract.mjs';
const fail=text=>{throw new Error(text);};
function decoded(value,size){
  if(typeof value!=='string'||value.length!==4*Math.ceil(size/3)||!/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value))fail('像元编码不符合协议');
  const raw=atob(value);if(raw.length!==size)fail('像元数据长度不符');
  return Uint8Array.from(raw,c=>c.charCodeAt(0));
}
function gridCheck(grid){
  const {width,height,epsg,crs,projected,transform:t}=grid||{};
  if(!Number.isInteger(width)||!Number.isInteger(height)||width<1||height<1||width*height>contract.limits.pixels||Math.max(width,height)>contract.limits.dimension)fail('浏览器像元预算超限，请先裁剪或选择 GIS 服务');
  if(!Number.isInteger(epsg)||epsg<1||epsg>65535||crs!=='EPSG:'+epsg||typeof projected!=='boolean'||!Array.isArray(t)||t.length!==6||!t.every(Number.isFinite)||t[0]<=0||t[4]>=0||t[1]!==0||t[3]!==0)fail('需要标准北向 EPSG 网格');
  return width*height;
}
function inputCheck(tool,input){
  const allowed=tool==='raster.index'?['source','index','band_a','band_b','negative_reflectance']:['source','band','quantity','unit','positive_direction','reference'];
  if(!input||Object.keys(input).some(k=>!allowed.includes(k)))fail('栅格参数包含未支持的字段');
  const ref=input.source;
  if(!ref||!['raster','artifact'].includes(ref.kind)||typeof ref.id!=='string'||!ref.id.length||ref.id.length>128||Object.keys(ref).some(k=>!['kind','id'].includes(k)))fail('需要合法的栅格引用');
  const indices=tool==='raster.index'?[input.band_a,input.band_b]:[input.band];
  if(indices.some(n=>!Number.isInteger(n)||n<1||n>16)||new Set(indices).size!==indices.length)fail('选择来源中存在的不同波段');
  if(tool==='raster.index'){
    if(!['NDVI','NDWI','MNDWI','NDBI'].includes(input.index)||!['mask','allow_clipped'].includes(input.negative_reflectance))fail('指数或负反射率策略不符');
  }else if(!['velocity','displacement'].includes(input.quantity)||!['m','mm','m/year','mm/year'].includes(input.unit)||!['toward','away'].includes(input.positive_direction)||typeof input.reference!=='string'||!input.reference.trim()||input.reference.length>300||(input.quantity==='velocity')!==input.unit.endsWith('/year'))fail('请明确 InSAR 类型、单位、参考基准与 LOS 方向');
  return indices;
}
function summary(values,valid){
  let count=0,min=Infinity,max=-Infinity,total=0,compensation=0;
  for(let i=0;i<values.length;i++)if(valid[i]){const v=values[i];count++;min=Math.min(min,v);max=Math.max(max,v);const y=v-compensation,t=total+y;compensation=(t-total)-y;total=t;}
  const mean=count?total/count:null;
  if(mean!==null&&!Number.isFinite(mean))fail('像元统计超出有限数值范围，请选择 GIS 服务');
  return {valid_count:count,minimum:count?min:null,maximum:count?max:null,mean};
}
export function executeRaster(snapshot){
  const {tool_id,tool_version,engine_version,input,grid,bands,semantics}=snapshot||{};
  if(contract.tools[tool_id]!==tool_version||engine_version!==contract.version)fail('浏览器栅格引擎版本不符');
  const n=gridCheck(grid),indices=inputCheck(tool_id,input);
  if(!Array.isArray(bands)||bands.length!==indices.length||bands.length>contract.limits.bands||new Set(bands.map(b=>b.index)).size!==bands.length||bands.some(b=>!indices.includes(b.index))||n*9*bands.length>contract.limits.input_bytes)fail('波段数量或像元预算不符');
  if(!snapshot.source?.resource||snapshot.source.resource.kind!==input.source.kind||snapshot.source.resource.id!==input.source.id)fail('像元来源绑定与参数不一致');
  const frames=new Map();
  for(const band of bands){
    const data=decoded(band.values_base64,n*8),valid=decoded(band.valid_base64,n),view=new DataView(data.buffer),values=new Float64Array(n);
    for(let i=0;i<n;i++){values[i]=view.getFloat64(i*8,true);if(![0,1].includes(valid[i])||!Number.isFinite(values[i])||!valid[i]&&values[i]!==0)fail('像元有效位或有限值不符合快照协议');}
    frames.set(band.index,{values,valid});
  }
  const values=new Float64Array(n),valid=new Uint8Array(n);let metadata;
  if(tool_id==='raster.index'){
    const a=frames.get(input.band_a),b=frames.get(input.band_b);let negative=0,clipped=0,observed=0,aboveOne=0;
    for(let i=0;i<n;i++){
      if(!a.valid[i]||!b.valid[i])continue;
      const av=a.values[i],bv=b.values[i],denominator=av+bv,isNegative=av<0||bv<0;
      observed++;
      if(av>1||bv>1)aboveOne++;
      if(isNegative)negative++;
      if(!Number.isFinite(denominator)||Math.abs(denominator)<=1e-12||input.negative_reflectance==='mask'&&isNegative)continue;
      const value=(av-bv)/denominator;if(!Number.isFinite(value))continue;
      if(value<-1||value>1)clipped++;
      values[i]=Math.max(-1,Math.min(1,value));valid[i]=1;
    }
    const roles={NDVI:['NIR','red'],NDWI:['green','NIR'],MNDWI:['green','SWIR1'],NDBI:['SWIR','NIR']}[input.index];
    if(!semantics?.calibration||Object.values(semantics.calibration).length!==4||!Object.values(semantics.calibration).every(v=>typeof v==='number'&&Number.isFinite(v)))fail('缺少有限标定参数');
    metadata={index:input.index,formula:'(A-B)/(A+B)',band_a:input.band_a,band_b:input.band_b,band_a_role:roles[0],band_b_role:roles[1],negative_reflectance:input.negative_reflectance,negative_pixel_count:negative,clipped_count:clipped,excluded_count:n-valid.reduce((a,b)=>a+b,0),calibrated_once:true,calibration:structuredClone(semantics.calibration),mask_policy:'both source masks; finite calibrated values; nonzero denominator; explicit negative-reflectance policy',...summary(values,valid)};
    const warnings=[];
    if(metadata.excluded_count*2>n)warnings.push(`掩膜比例过高（${Math.round(metadata.excluded_count*1000/n)/10}%），请检查 NoData、质量掩膜和定标参数。`);
    const calibrated=Object.entries(metadata.calibration).some(([key,value])=>value!==(key.endsWith('scale')?1:0));
    for(const [count,reason] of [[negative,'为负'],[calibrated?aboveOne:0,'超过 1']]){
      if(count*2>observed)warnings.push(`超过一半的有效输入像元至少一个波段反射率${reason}，请核对比例因子（scale）和偏移量（offset）。`);
    }
    metadata.warnings=warnings;
  }else{
    const source=frames.get(input.band),factor=(input.unit.startsWith('m/')||input.unit==='m'?1000:1)*(input.positive_direction==='away'?-1:1);
    for(let i=0;i<n;i++)if(source.valid[i]){values[i]=source.values[i]*factor;valid[i]=1;if(!Number.isFinite(values[i]))fail('单位转换超出有限数值范围');}
    metadata={quantity:input.quantity,input_unit:input.unit,output_unit:input.quantity==='velocity'?'mm/year':'mm',component:'LOS',input_positive_direction:input.positive_direction,output_positive_direction:'toward',reference:input.reference,interpretation:'relative line-of-sight change; vertical uplift/subsidence is not inferred'};
  }
  const statistics=summary(values,valid),output=new Float32Array(n);output.fill(NaN);
  for(let i=0;i<n;i++)if(valid[i]){output[i]=values[i];if(!Number.isFinite(output[i]))fail('结果无法表示为 Float32，请选择 GIS 服务');}
  return {width:grid.width,height:grid.height,grid:structuredClone(grid),values:output,metadata,statistics};
}
