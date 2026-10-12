// Session binding is Host-owned. Client references cannot choose a foreign project.
export function referenceRoute(ctx, api, bindings) {
 return {path:'/api/geospace/references',methods:['POST'],requestBody:'buffered',async fetch(request){
  try {
   const raw=await request.text();
   if(Buffer.byteLength(raw)>8192)return Response.json({error:'引用请求过大'},{status:413});
   const body=JSON.parse(raw);
   if(!body||typeof body!=='object'||Array.isArray(body)||Object.keys(body).some(key=>!['session_id','action','reference'].includes(key))||typeof body.session_id!=='string'||!body.session_id||body.session_id.length>128||!['list','resolve'].includes(body.action))throw new Error('引用请求无效');
   const result=await ctx.sessionController.resolveAgent(body.session_id);
   if('error' in result)throw new Error('DSH 会话不可用');
   const binding=bindings.get(result.agent);
   if(!binding){
    if(body.action==='list')return Response.json({references:[],truncated:false});
    return Response.json({error:'此会话尚未绑定 GIS 工程，请打开工程助手后重新引用'},{status:409});
   }
   let call;
   if(body.action==='list'){
    if(body.reference!==undefined)throw new Error('目录查询不接受资源参数');
    call={path:'/v1/projects/'+binding.projectId+'/references'};
   }else{
    const ref=body.reference;
    if(!ref||typeof ref!=='object'||Array.isArray(ref)||Object.keys(ref).some(key=>!['project_id','type','id','version'].includes(key))||ref.project_id!==binding.projectId||!['layer','task'].includes(ref.type)||typeof ref.id!=='string'||!/^[A-Za-z0-9-]{1,128}$/.test(ref.id)||typeof ref.version!=='string'||!/^(?:sha256:[a-f0-9]{64}|[A-Za-z0-9-]{1,128})$/.test(ref.version))throw new Error('引用不属于此工程或格式无效，请重新选择');
    const {project_id,...selection}=ref;
    call={method:'POST',path:'/v1/projects/'+project_id+'/references/resolve',body:selection};
   }
   const reply=await api.reply(call,request.signal);
   if(bindings.get(result.agent)?.projectId!==binding.projectId)return Response.json({error:'会话工程已变化，请重新引用'},{status:409});
   if(reply.status>=400)return Response.json({error:reply.status===404?'引用的图层已移除或成果不可用，请重新选择':reply.status===409?'引用的资源版本已变化，请重新选择':'GIS 引用校验失败，请检查服务'},{status:reply.status});
   if(body.action==='resolve'){
    const refs=binding.references||(binding.references=new Map()),identity=JSON.stringify(body.reference);
    let entry=refs.get(identity);
    if(!entry){entry={key:'R'+(binding.referenceSequence=(binding.referenceSequence||0)+1),reference:reply.data};refs.set(identity,entry);}
    else entry.reference=reply.data;
    while(refs.size>16)refs.delete(refs.keys().next().value);
    const punctuation=String.fromCharCode(92,96)+'*_{}[]()#+.!<>|~-';
    const name=Array.from(String(reply.data.name||'工程数据').slice(0,200)).map(char=>char.charCodeAt(0)<32?' ':punctuation.includes(char)?String.fromCharCode(92)+char:char).join('');
    return Response.json({...reply.data,display_text:'引用'+(reply.data.type==='layer'?'图层':'成果')+'：'+name+'（'+entry.key+'）'});
   }
   return Response.json(reply.data);
  }catch(error){
   if(request.signal.aborted)throw error;
   return Response.json({error:error instanceof SyntaxError?'引用请求不是有效 JSON':error.message||'GIS 引用不可用'},{status:400});
  }
 }};
}
