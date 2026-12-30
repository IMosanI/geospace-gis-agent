import {desktopTools} from '../../../packages/geospace-mcp/src/qgis.mjs';

// Only the local Web host can see an opted-in desktop session. No path or script arguments.
export function desktopAgent(api, tools=desktopTools([])){
 const registry=new Map(tools.map(t=>[t.name,t]));
 const tickets=new Map();
 return async function bridge(input,origin,signal){
  const {project_id,session,action,name}=input;
  if(!/^[A-Za-z0-9-]{1,128}$/.test(project_id))throw Error('工程编号无效');
  const call=(op,params={})=>registry.get('qgis_'+op).execute(op==='status'?{}:{project_id,session,...params},{signal});
  const {sessions}=(await call('status')).data;
  const available=sessions.filter(s=>s.project_id===project_id&&s.web_url===origin);
  if(action==='sessions')return {sessions:available.map(s=>({session:s.session,project:s.project}))};
  if(!available.some(s=>s.session===session))throw Error('未找到与当前 Web 服务和工程匹配的 QGIS 会话');
  const project=await api.data({path:'/v1/projects/'+project_id},signal);
  const {layers}=(await call('layers')).data;
  const versions=new Map(project.layers.map(l=>[l.id,l.resource.version]));
  const linked=layers.filter(l=>l.bound&&versions.has(l.result_id)&&versions.get(l.result_id)===l.version);
  const key=project_id+':'+session;
  const token=JSON.stringify([project.revision,linked.map(l=>[l.id,l.visible,l.version])]);
  if(action==='preview'){
   const result=(await call('scene',{web_url:origin})).data;
   if(result.revision!==project.revision)throw Error('工程版本已变化，请重新预览');
   tickets.set(key,token);
   return {revision:project.revision,matched:result.matched,bookmarks:result.bookmarks,groups:result.groups,
     layers:linked.map(l=>({id:l.id,name:l.name,visible:l.visible,webId:l.result_id}))};
  }
  if(action==='canvas')return {png:(await call('render')).images?.[0]?.data};
  if(action==='layout-preview'||action==='open'){
   const result=await call('layout',{operation:action==='open'?'open':'preview',name});
   return {png:result.images?.[0]?.data,opened:result.data.opened};
  }
  if(tickets.get(key)!==token||input.revision!==project.revision||input.confirm!==true)throw Error('两端状态已变化或未确认，请重新预览');
  tickets.delete(key);
  if(action==='push')return (await call('scene',{web_url:origin,revision:project.revision,apply:true})).data;
  if(action==='pull'){
   const seen=new Set();
   const steps=linked.map(l=>{
    if(seen.has(l.result_id))throw Error('桌面存在重复绑定，请先清理');
    seen.add(l.result_id);
    return {action:'layer',layer_id:l.result_id,visible:l.visible};
   });
   if(!steps.length||steps.length>32)throw Error('仅支持 1 至 32 个匹配同版本的图层');
   return api.data({method:'POST',path:'/v1/projects/'+project_id+'/map-plan',body:{revision:project.revision,mode:'apply',steps}},signal);
  }
  if(action==='create'){
   if(!Array.isArray(input.ids)||input.ids.length<1||input.ids.length>6||!input.ids.every(id=>linked.some(l=>l.id===id)))throw Error('请选择 1–6 个匹配图层');
   const panels=input.ids.map((layer_id,i)=>({layer_id,title:'('+String.fromCharCode(97+i)+')'}));
   return (await call('layout',{operation:'create',name,panels,width:180,columns:Math.min(2,panels.length),north:true,scale:true,legend:true})).data;
  }
  throw Error('不支持的桌面操作');
 };
}
