// Keep the original per-project session ID for existing conversations.
export function conversationKey(project,thread=''){
  if(!/^[A-Za-z0-9-]{1,128}$/.test(project)||thread&&!/^[a-f0-9]{32}$/.test(thread))throw new Error('工程或对话编号无效');
  return thread?project+'_'+thread:project;
}
export function allowInPlan(name,args){
  switch(name){
    case 'gis_inspect':case 'gis_context':case 'gis_status':case 'gis_tools':case 'gis_ask_user':case 'gis_qgis_tools':return true;
    case 'gis_library':return ['list','preview','history','join_preview'].includes(args.action);
    case 'gis_layer':return args.action==='list';
    case 'gis_projects':return !args.name;
    case 'gis_vector':return ['search','preview'].includes(args.action);
    case 'gis_map_plan':return args.mode!=='apply';
    case 'gis_run':return args.dry_run===true;
    case 'gis_pipeline':return ['status','list'].includes(args.action)||(!args.action||args.action==='run')&&args.dry_run===true;
    case 'gis_task':return args.action!=='cancel';
    case 'gis_result':return !args.save_map;
    default:return false;
  }
}
