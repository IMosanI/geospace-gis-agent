const id={type:'string',pattern:'^[A-Za-z0-9-]{1,128}$'};
const number={type:'number'},flag={type:'boolean'};
const schema=(properties,required)=>({type:'object',properties,required,additionalProperties:false});
export function mapTools(api){
 const tools=[true,false].map(read=>({
  name:read?'gis_map_state':'gis_map_command',
  description:read?'Read project revision, saved views, snapshots, layer flags and reversible map history. Use gis_projects get for layer IDs.':
    'Apply one revision-checked map operation. layer changes active pane visibility/style, source_id copies style, scale is [min,max] scale denominators ([0,0] clears), locked protects styling and removal. group moves members into name (slash-separated nested path, omit name to ungroup). camera patches active view. bookmark/snapshot save by name, restore/forget use name. replay restores a history step. Read state again on conflicts.',
  inputSchema:read?schema({project_id:id},['project_id']):schema({
   project_id:id,revision:{type:'integer',minimum:1},action:{type:'string',enum:['layer','group','camera','bookmark','snapshot','restore','forget','undo','redo','replay']},
   name:{type:'string',maxLength:200},step:{type:'integer'},layer_id:id,members:{type:'array',items:id,minItems:1,maxItems:100},source_id:id,visible:flag,favorite:flag,locked:flag,
   scale:{type:'array',items:{type:'integer',minimum:0},minItems:2,maxItems:2},
   style:{type:'object',description:'Partial GeoSpace LayerStyle, e.g. opacity, color or extrusion.'},
   view:schema({mode:{type:'string',enum:['2d','3d']},center:{type:'array',items:number,minItems:2,maxItems:2},zoom:number,bearing:number,pitch:number,vertical_exaggeration:number,terrain_source:id,basemap:{type:'string',enum:['blank','osm','satellite']}},[])
  },['project_id','action','revision']),
  annotations:{readOnlyHint:read,destructiveHint:!read,idempotentHint:read,openWorldHint:false},
  async execute({project_id,...args},{signal}={}){
   if(!/^[A-Za-z0-9-]{1,128}$/.test(project_id||''))throw Error('Invalid project_id');
   const path='/v1/projects/'+project_id+'/map-'+(read?'state':'command');
   const result=await api.data(read?{path}:{method:'POST',path,body:{...args,origin:'agent'}},signal);
   return {data:read?result:{project_id,revision:result.revision,action:args.action}};
  }
 }));

 const {revision,project_id,...step}=tools[1].inputSchema.properties;
 step.action={type:'string',enum:['camera','layer','group']};
 tools.push({name:'gis_map_plan',description:'Preview (default) or apply up to 32 cartographic edits atomically. Review changed fields and resulting visible IDs, then submit the same steps with mode apply and the same revision. One undo restores the whole batch.',
   inputSchema:schema({project_id,revision,mode:{type:'string',enum:['preview','apply']},steps:{type:'array',minItems:1,maxItems:32,items:schema(step,['action'])}},['project_id','revision','steps']),
   annotations:{readOnlyHint:false,destructiveHint:true,idempotentHint:false,openWorldHint:false},
   async execute({project_id,...body},{signal}={}){
     if(!/^[A-Za-z0-9-]{1,128}$/.test(project_id||''))throw Error('Invalid project ID');
     return {data:await api.data({method:'POST',path:'/v1/projects/'+project_id+'/map-plan',body},signal)};
   }});
 const point={type:'array',items:number,minItems:2,maxItems:2};
 tools.push({name:'gis_scene_analysis',description:'Screening analysis on a DEM. sight takes start and end [longitude,latitude]. viewshed uses start or center. flood uses level in metres and optional connected seed start. cut_fill uses level. Returns approximate metrics and optional overlay PNG (maximum 192 x 192).',
   inputSchema:schema({project_id,layer_id:id,mode:{type:'string',enum:['sight','viewshed','cut_fill','flood']},level:number,observer:number,target:number,start:point,end:point},['project_id','layer_id','mode']),
   annotations:{readOnlyHint:true,destructiveHint:false,idempotentHint:true,openWorldHint:false},
   async execute({project_id,layer_id,...body},{signal}={}){
     if(![project_id,layer_id].every(k=>typeof k==='string'&&/^[A-Za-z0-9-]{1,128}$/.test(k)))throw Error('Invalid project or layer ID');
     const {png,...data}=await api.data({method:'POST',path:'/v1/projects/'+project_id+'/layers/'+layer_id+'/scene-analysis',body},signal);
     return png?{data,images:[{mimeType:'image/png',data:png}]}:{data};
   }});
 return tools;
}
