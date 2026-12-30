export function processingInput(algorithm_id, contract, output_parameter=Object.keys(contract.outputs)[0]) {
  const data={algorithm_id,bindings:{},sources:[],rasters:[],parameters:{},output_parameter};
  for(const p of Object.values(contract.parameters)){
    if(p.kind==='resource'&&!p.optional) appendBinding(data,p,p.allowed_resource_kinds?.[0]||p.resource_kind);
    else if(!p.optional&&p.default!=null&&p.kind!=='unsupported') data.parameters[p.name]=p.default;
  }
  return data;
}
export function appendBinding(data,p,kind){
  const list=kind==='vector'?data.sources:data.rasters;
  const key=kind+':'+list.length;
  list.push({});
  data.bindings[p.name]=p.resource_kind==='multiple'?[...(data.bindings[p.name]||[]),key]:key;
}
export function socketName(parameters,slot,index){
  const id=(slot==='sources'?'vector':'raster')+':'+index;
  return Object.entries(parameters?.bindings||{}).find(([,value])=>[value].flat().includes(id))?.[0];
}
export function outputKind(tool,node){
  if(node?.tool_id!=='qgis.run')return tool?.output_type;
  const p=node.parameters;
  return tool?.contracts?.[p.algorithm_id]?.outputs?.[p.output_parameter||'OUTPUT']?.kind||'any';
}
export function studyGraph(layers,periods=['2001','2011','2021','delta']){
  const nodes=[],edges=[];
  function add(id,kind,label,x,y,extra={}){
    const matches=layers.filter(l=>l.name===label);
    nodes.push({id,kind,label,position:{x,y},...(kind==='input'?{layer_id:matches.length===1?matches[0].id:null}:{}),...extra});
  }
  function link(source,target,target_port='source'){edges.push({id:'e'+edges.length,source,target,target_port});}
  function native(id,label,algorithm,x,y,parameters={},raster=false){
    add(id,'tool',label,x,y,{tool_id:'qgis.run',implementation_id:'qgis',parameters:{
      algorithm_id:'native:'+algorithm,...(raster?{}:{calculation_crs:'EPSG:32650'}),sources:[{}],rasters:raster?[{}]:[],
      bindings:{INPUT:'vector:0',...(raster?{INPUT_RASTER:'raster:0'}:{})},parameters,output_parameter:'OUTPUT'}});
  }
  add('zones','input','赣州18县区',40,60);
  native('repair','修复县界','fixgeometries',360,60,{METHOD:1});
  native('merge','融合研究区','dissolve',700,60);
  link('zones','repair','sources:0');link('repair','merge','sources:0');
  periods.forEach((t,i)=>{
    const y=340+255*i;
    add('r'+t,'input','RSEI_'+t,360,y);
    add('clip'+t,'tool','掩膜裁剪 · '+t,700,y,{tool_id:'raster.clip_mask',parameters:{crop:false,all_touched:false,band:1}});
    link('r'+t,'clip'+t);link('merge','clip'+t,'mask');
    native('stats'+t,'县域统计 · '+t,'zonalstatisticsfb',1050,y,{COLUMN_PREFIX:'z_',RASTER_BAND:1,STATISTICS:[0,2]},true);
    link('repair','stats'+t,'sources:0');link('clip'+t,'stats'+t,'rasters:0');
    add('out'+t,'output','县域 RSEI · '+t,1400,y);link('stats'+t,'out'+t);
  });
  return {version:1,name:'赣州 RSEI · 县域分区统计',nodes,edges,groups:[],notes:[]};
}
