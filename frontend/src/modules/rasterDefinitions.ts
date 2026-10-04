import type { ToolDefinition, ToolDraft } from './types.ts';
import { defaultDraft } from './tools/shared.ts';
import { queryInput, DEFAULT_QUERY } from '../lib/toolInputs.ts';
export type FieldSpec = {key:string;label:string;type:'number'|'text'|'select';value:string;options?:string[];optional?:boolean};
export type AnalysisDefinition = ToolDefinition & {resource:'raster';fields:FieldSpec[]};
const band:FieldSpec={key:'band',label:'波段索引（从1开始）',type:'number',value:'1'};
const threshold:FieldSpec[]=[{key:'minimum',label:'最小值（含边界）',type:'number',value:'0.4'},{key:'maximum',label:'最大值（含边界）',type:'number',value:'1'}];
const insar:FieldSpec[]=[band,{key:'quantity',label:'成果数量',type:'select',value:'',options:['velocity','displacement']},{key:'insarUnit',label:'原始单位（须与数量一致）',type:'select',value:'',options:['mm/year','m/year','mm','m']},{key:'positive_direction',label:'原始正值方向',type:'select',value:'',options:['away','toward']},{key:'reference',label:'参考点 / 参考时段（必填）',type:'text',value:''}];
function number(value:unknown,label:string){const v=Number(value);if(String(value??'').trim()===''||!Number.isFinite(v)||Number.isInteger(v)&&!Number.isSafeInteger(v))throw new Error(label+'须为有限安全数值');return v;}
const items:[string,string,FieldSpec[]][]=[
 ['raster.describe','栅格元数据',[band]],['raster.ndvi','NDVI / 波段与质量掩膜',[{key:'red_band',label:'红波段索引',type:'number',value:'1'},{key:'nir_band',label:'近红外波段索引',type:'number',value:'2'},{key:'quality_band',label:'质量分类波段（可选）',type:'number',value:'',optional:true},{key:'quality_values',label:'保留质量类别（逗号分隔）',type:'text',value:'4,5,6'},...['red_scale','red_offset','nir_scale','nir_offset'].map(key=>({key,label:key+'（空白使用GeoTIFF元数据）',type:'number' as const,value:'',optional:true}))]],
 ['raster.threshold','栅格阈值 / 面积',[band,...threshold]],['raster.clip','栅格范围裁剪',[band,{key:'bbox',label:'裁剪bbox / 西,南,东,北',type:'text',value:'114.16,22.31,114.19,22.34'}]],
 ['raster.stats','栅格全分辨率统计',[band]],['raster.points','阈值像元转点',[band,...threshold,{key:'max_features',label:'完整点结果上限（最多2000）',type:'number',value:'2000'}]],
 ['raster.reproject','栅格重投影',[band,{key:'target_crs',label:'目标EPSG坐标系',type:'text',value:'EPSG:32650'}]],
 ['insar.describe','InSAR / 结果语义解析',insar],['insar.normalize','InSAR / LOS单位方向归一',insar],['insar.anomaly','InSAR / 形变异常区',[...insar,{key:'absolute_threshold_mm',label:'绝对阈值（归一后mm或mm/year）',type:'number',value:'15'},{key:'max_regions',label:'完整区域数上限',type:'number',value:'1000'}]],
];
export const rasterDefinitions:AnalysisDefinition[]=items.map(([id,title,fields])=>({id,title,category:id.startsWith('insar.')?'InSAR':'栅格',resource:'raster',fields,
 defaultDraft:()=>({...defaultDraft(),rasterId:'',...Object.fromEntries(fields.map(field=>[field.key,field.value]))}),
 buildInput:(draft:ToolDraft)=>{
  if(!draft.rasterId)throw new Error('请选择栅格资源');
  if (id.startsWith('insar.') && ['quantity','insarUnit','positive_direction','reference'].some(key=>!String(draft[key]??'').trim())) throw new Error('请核对并填写InSAR数量、原始单位、正值方向与参考信息');
  const input:Record<string,unknown>={source:{kind:'raster',id:draft.rasterId}};
  for(const field of fields){const value=draft[field.key];if(field.optional&&String(value??'').trim()==='')continue;
   if(field.key==='quality_values'){input.quality_values=String(value).split(',').map(v=>number(v,'质量类别'));continue;}
   if(field.key==='bbox'){const parsed=queryInput('raster',{...DEFAULT_QUERY,bbox:String(value)});if(!parsed.bbox)throw new Error('裁剪范围必填');input.bbox=parsed.bbox;continue;}
   input[field.key==='insarUnit'?'unit':field.key]=field.type==='number'?number(value,field.label):String(value??'');
  }return input;
 },acceptArtifact:artifact=>id==='raster.points'||id==='insar.anomaly'?artifact.type==='FeatureCollection':artifact.type==='RasterResult'}));
export const mapDefinition:ToolDefinition={id:'map.compose',title:'专题制图 / SVG',category:'制图',defaultDraft:()=>({...defaultDraft(),title:'空间分析专题图',legend:'分析要素',color:'#d58b37',sourceMode:'dataset',artifactId:''}),
 buildInput:draft=>{if(draft.sourceMode==='artifact'&&!draft.artifactId||draft.sourceMode!=='artifact'&&!draft.sourceId)throw new Error('请选择数据或填写已保存矢量产物ID');return{source:{kind:draft.sourceMode==='artifact'?'artifact':'dataset',id:draft.sourceMode==='artifact'?draft.artifactId:draft.sourceId},title:draft.title,legend:draft.legend,color:draft.color};},acceptArtifact:artifact=>artifact.type==='MapLayout'};

export function scientificSourcePatch(rasterId:string,provenance:Record<string,any>|undefined,role?:string){
 const semantic=provenance?.insar || (role==='insar'&&provenance?.operation?.output_unit?{quantity:provenance.operation.quantity,unit:provenance.operation.output_unit,positive_direction:provenance.operation.output_positive_direction,reference:provenance.operation.reference}:null);
 return {rasterId,...(semantic?{quantity:semantic.quantity,insarUnit:semantic.unit,positive_direction:semantic.positive_direction,reference:semantic.reference}:{quantity:'',insarUnit:'',positive_direction:'',reference:''})};
}
