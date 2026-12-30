import { mkdir, writeFile } from 'node:fs/promises';
import { dirname, extname, isAbsolute } from 'node:path';
import { resolveLocalPath } from './runtime.mjs';

const presets = {
  single: {width:85,height:96,columns:1},
  double: {width:180,height:110,columns:2},
  six: {width:180,height:235,columns:2},
  a4: {width:210,height:297,columns:2},
};
const media = {pdf:'application/pdf',png:'image/png',svg:'image/svg+xml',tiff:'image/tiff'};
const choices = values => ({type:'string',enum:values});
const range = (minimum,maximum,type='number') => ({type,minimum,maximum});
const array = (items,maxItems) => ({type:'array',items,maxItems});
const object = (properties,required=[]) => ({type:'object',additionalProperties:false,properties,required});
const label = {type:'string',maxLength:100};
const flag = {type:'boolean'};
const column = array({type:['number','null']},10000);
const kinds = ['bars','histogram','line','scatter','grouped','stacked','box','violin','correlation','matrix'];
const chart = {
  kind:choices(kinds), title:label,xlabel:label,ylabel:label,
  names:{...array(label,10),description:'One name per series.'},
  series:{...array(column,10),description:'Equal-length numeric columns. Use null for missing values.'},
  labels:array(label,10000),x:column,error:column,bins:range(0,50,'integer'),decimals:range(0,6,'integer'),
  limit:range(1,50,'integer'),order:choices(['asc','desc','report']),regression:flag,show_values:flag,
  lower:{type:'number'},upper:{type:'number'},
};
const panel = object({...chart,kind:choices([...kinds,'map']),
  asset:{type:'string',description:'For kind map, use the MapLayout artifact_id from gis_run.'}},['kind']);
const layout = {
  preset:choices(Object.keys(presets)),width:range(60,320),height:range(45,420),columns:range(1,3,'integer'),
  dpi:{type:'integer',enum:[120,300,600]},font:range(6,14),stroke:range(.4,3),
  family:choices(['sans','serif']),palette:choices(['ocean','earth','accessible','ink']),
  shared:{...flag,description:'Merge matching bottom legends of at least two publication classification maps.'},
};
const sheet = {...layout,panels:{...array(panel,6),minItems:1}};
const definitions = [
  ['gis_chart','Preview one statistical chart as PNG. Pass kind, names, series and optionally labels or x (required for scatter).',
    object({...layout,...chart},['kind','names','series'])],
  ['gis_figure','Compose 1–6 maps and charts. Returns a PNG and reusable sheet parameters. Width/height in mm, font/stroke in pt.',
    object(sheet,['panels'])],
  ['gis_figure_preview','Return a quick 120 DPI PNG for visual review. Use gis_figure_check for final resolution.',
    object(sheet,['panels'])],
  ['gis_figure_check','Render at target DPI to check layout bounds, label collisions, shared legend compatibility and pixel budget. No file written.',
    object(sheet,['panels'])],
  ['gis_figure_export','Render to a NEW absolute workspace file (.pdf, .png, .svg, .tiff or .tif). Format inferred from extension.',
    object({...sheet,output_path:{type:'string'}},['panels','output_path'])],
  ['gis_style','List academic layout presets, palettes, fonts and allowed export locations. Override preset fields on any figure call.',object({})],
];

export function figureTools(api, allowedRoots) {
  return definitions.map(([name,description,inputSchema]) => {
    const exporting = name==='gis_figure_export';
    return {
      name,description,inputSchema,
      annotations:{readOnlyHint:!exporting,destructiveHint:false,idempotentHint:!exporting,openWorldHint:false},
      async execute(args={}, {signal}={}) {
        if(name==='gis_style') return {data:{presets,palettes:layout.palette.enum,families:layout.family.enum,
          formats:Object.keys(media),kinds,allowedRoots,units:'mm, pt',max_pixels:20000000}};
        for(const key of Object.keys(args)) {
          if(!Object.hasOwn(inputSchema.properties,key)) throw new Error('Unexpected figure field: '+key);
        }
        const {preset='double',output_path,...input}=args;
        if(!Object.hasOwn(presets,preset)) throw new Error('Unknown figure preset');
        if(name==='gis_chart'){
          const item={};
          for(const key of Object.keys(chart)){
            if(Object.hasOwn(input,key)){item[key]=input[key];delete input[key];}
          }
          if(!kinds.includes(item.kind)) throw new Error('Unknown chart kind');
          input.panels=[item];
        }
        let path, fmt='png';
        if(exporting){
          if(typeof output_path!=='string'||!isAbsolute(output_path)) throw new Error('Provide an absolute output_path');
          path=await resolveLocalPath(output_path,{allowedRoots});
          fmt=extname(path).slice(1).toLowerCase();
          if(fmt==='tif') fmt='tiff';
          if(!Object.hasOwn(media,fmt)) throw new Error('Expected PDF, SVG, PNG or TIFF');
        }
        const spec={...presets[preset],dpi:300,...input};
        const preview=name==='gis_figure_preview'||name==='gis_chart'||name==='gis_figure';
        const body={...spec,fmt,dpi:preview?120:spec.dpi};
        const response=await api.reply({method:'POST',path:'/v1/figures',body},signal);
        if(response.status!==200 || response.encoding!=='base64'||response.media_type?.split(';')[0]!==media[fmt]){
          throw new Error('Figure '+response.status+': '+JSON.stringify(response.data?.detail??'Unexpected response').slice(0,600));
        }
        const data={format:fmt,dpi:body.dpi,width_mm:body.width,height_mm:body.height,
          panels:body.panels.length,bytes:Buffer.byteLength(response.data,'base64')};
        if(exporting){
          signal?.throwIfAborted();
          await mkdir(dirname(path),{recursive:true});
          await writeFile(path,Buffer.from(response.data,'base64'),{flag:'wx',signal});
          return {data:{...data,output_path:path}};
        }
        if(!preview) return {data:{...data,layout_ok:true,review:'Check map scale, source resolution, units and classification manually.'}};
        if(name!=='gis_figure_preview') data.sheet=spec;
        return {data,images:[{mimeType:media.png,data:response.data}]};
      },
    };
  });
}
