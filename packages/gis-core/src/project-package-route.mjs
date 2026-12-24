// Exact authenticated binary route. No caller-supplied backend paths or origins.
const maxBytes=2*1024*1024*1024;
const validId=value=>typeof value==='string'&&/^[A-Za-z0-9-]{1,128}$/.test(value);

export function projectPackageRoute(api){
  return {path:'/api/geospace/project-package',methods:['GET','POST'],requestBody:'streaming',async fetch(request){
    let overflow=false;
    try{
      const query=new URL(request.url).searchParams;
      let path,options={signal:request.signal,redirect:'error'};
      if(request.method==='GET'){
        const keys=[...query.keys()];
        if(keys.some(key=>!['project_id','format','task_id','model_id','include_inputs','model_revision','input_digest'].includes(key))||query.getAll('project_id').length!==1||!validId(query.get('project_id')))throw new Error('工程包需要有效的工程标识');
        const fmt=query.get('format')||'geospace';
        if(query.getAll('format').length>1||!['geospace','qgis','arcgis','research'].includes(fmt))throw new Error('不支持的工程包导出格式');
        const research=fmt==='research';
        const task=query.get('task_id'),model=query.get('model_id'),include=query.get('include_inputs'),revision=query.get('model_revision'),digest=query.get('input_digest');
        if(query.getAll('task_id').length>1||query.getAll('model_id').length>1||query.getAll('include_inputs').length>1||query.getAll('model_revision').length>1||query.getAll('input_digest').length>1
          ||research!==Boolean(task||model)||(task!==null&&!validId(task))||(model!==null&&!validId(model))
          ||(task&&model)||(model&&(include!=='true'||!/^\d+$/.test(revision||'')||!Number.isSafeInteger(Number(revision))||Number(revision)<1||!/^[0-9a-f]{64}$/.test(digest||'')))||(!model&&(include!==null||revision!==null||digest!==null)))throw new Error('研究包需要一个有效的任务或模型，模型包须授权包含输入数据');
        path='/v1/projects/'+query.get('project_id')+'/package'+(fmt==='geospace'?'':'?format='+fmt)
          +(task?'&task_id='+task:model?'&model_id='+model+'&include_inputs=true&model_revision='+revision+'&input_digest='+digest:'');
      }else if(request.method==='POST'){
        if([...query.keys()].some(key=>key!=='name')||query.getAll('name').length>1)throw new Error('工程包导入参数不正确');
        const name=query.get('name');
        if(name!==null&&(!name.trim()||name.length>200||/[\x00-\x1f\x7f]/.test(name)))throw new Error('新工程名称不正确');
        const key=request.headers.get('x-geospace-request-key');
        if(!validId(key))throw new Error('工程包导入需要有效的重试标识');
        const type=(request.headers.get('content-type')||'').split(';')[0].toLowerCase();
        if(!['application/zip','application/octet-stream'].includes(type))return Response.json({error:'请选择ZIP工程包'},{status:415});
        const length=request.headers.get('content-length');
        if(length!==null&&(!/^\d+$/.test(length)||Number(length)>maxBytes))return Response.json({error:'工程包不能超过2GiB'},{status:413});
        if(!request.body)throw new Error('工程包文件不能为空');
        let total=0;
        const limiter=new TransformStream({transform(chunk,controller){total+=chunk.byteLength;if(total>maxBytes){overflow=true;throw new Error('工程包不能超过2GiB');}controller.enqueue(chunk);}});
        path='/v1/project-packages/import'+(name===null?'':'?name='+encodeURIComponent(name.trim()));
        options={...options,method:'POST',body:request.body.pipeThrough(limiter),duplex:'half',headers:{'content-type':'application/zip','x-geospace-request-key':key}};
      }else return Response.json({error:'不支持的工程包操作'},{status:405});
      await api.prepare?.(request.signal);
      const response=await fetch(api.origin+path,options);
      const headers=new Headers({'cache-control':'no-store'});
      for(const key of ['content-type','content-length','content-disposition']){const value=response.headers.get(key);if(value!==null)headers.set(key,value);}
      return new Response(response.body,{status:response.status,headers});
    }catch(error){
      if(request.signal.aborted)throw error;
      return Response.json({error:overflow?'工程包不能超过2GiB':error.message==='fetch failed'?'GIS服务暂时不可用，请检查连接后重试。':error.message||'工程包传输失败'},{status:overflow?413:error.message==='fetch failed'?502:400});
    }
  }};
}
