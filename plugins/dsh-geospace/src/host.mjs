import Schema from '@deepseek-ai/schemastery';
import {homedir} from 'node:os';
import {join} from 'node:path';
import {clientFor} from './gateway.mjs';
import {probeService} from './service-status.mjs';
import {wasmAssetRoute} from './wasm-asset-route.mjs';
import {projectPackageRoute} from './project-package-route.mjs';
import {wmsTileRoute} from './wms-route.mjs';
import {NativeExtensions,createSynchronizer,coreCapabilities} from './native-extensions.mjs';
import {registerAssistant} from './assistant-host.mjs';
export const inject=['connection'];
export const Config=Schema.object({backendUrl:Schema.string().default('http://127.0.0.1:8768').description('本地GeoSpace GIS服务地址'),workspaceRoot:Schema.string().default(join(homedir(),'.geospace','workspaces')).description('GIS助手独立工作目录')});
export const meta={title:'GeoSpace GIS',description:'GIS工作台与可独立启停的分析、数据和助手组件'};
export function registerCore(ctx,api){
  ctx.connection.fetch.register(projectPackageRoute(api));
  ctx.connection.fetch.register(wmsTileRoute(api));
  ctx.connection.fetch.register(wasmAssetRoute());
  ctx.connection.fetch.register({path:'/api/geospace/status', methods:['GET'], requestBody:'buffered', async fetch(request) { return Response.json(await probeService(api, request.signal)); }});
  ctx.connection.fetch.register({
    path: '/api/geospace/request', methods: ['POST'], requestBody: 'buffered',
    async fetch(request) {
      try {
        const raw = await request.text();
        if (Buffer.byteLength(raw) > 24 * 1024 * 1024) return Response.json({ error: 'request too large' }, { status: 413 });
        return Response.json(await api.reply(JSON.parse(raw), request.signal));
      } catch (error) {
        if (request.signal.aborted) throw error;
        return Response.json({ error: error instanceof SyntaxError ? 'invalid JSON' : error.message }, { status: 400 });
      }
    },
  });
  ctx.connection.fetch.register({path:'/api/geospace/download',methods:['GET'],requestBody:'buffered',async fetch(request){
    try{
      const query=new URL(request.url).searchParams;
      if([...query.keys()].some(key=>!['project_id','layer_id'].includes(key)))throw new Error('invalid GIS download query');
      const projectId=query.get('project_id'),layerId=query.get('layer_id');
      if(query.getAll('project_id').length!==1||query.getAll('layer_id').length!==1||!projectId||!layerId||![projectId,layerId].every(id=>/^[A-Za-z0-9-]{1,128}$/.test(id)))throw new Error('invalid GIS download reference');
      const content=await api.data({path:'/v1/projects/'+projectId+'/layers/'+layerId+'/content'},request.signal);
      if(content.kind!=='raster'||typeof content.download_url!=='string')throw new Error('layer has no raster original');
      const response=await api.stream({path:content.download_url},request.signal);
      if(!response.ok){await response.body?.cancel();return Response.json({error:'GIS original unavailable'},{status:response.status});}
      const headers={'content-type':'image/tiff','content-disposition':'attachment; filename="GIS-raster.tif"','cache-control':'no-store'};
      const length=response.headers.get('content-length');if(length&&/^\d+$/.test(length))headers['content-length']=length;
      return new Response(response.body,{status:200,headers});
    }catch(error){if(request.signal.aborted)throw error;return Response.json({error:error.message||'GIS download unavailable'},{status:400});}
  }});
}
export function apply(ctx,config={}){
  const extensions=new NativeExtensions();
  const controller=new AbortController();
  let synchronize;
  const api=clientFor(process.env.GEOSPACE_BACKEND_URL||config.backendUrl,{beforeCall:(call,signal)=>call.path==='/v1/system/status'?undefined:synchronize(signal)});
  synchronize=createSynchronizer(extensions,api.origin,controller.signal);
  ctx.effect(()=>extensions.activateMany(coreCapabilities),'geospace core capabilities');
  ctx.provide('geospaceExtensions',{extensions,api,config,registerAssistant:child=>registerAssistant(child,config,api)});
  registerCore(ctx,api);
  ctx.connection.fetch.register({path:'/api/geospace/extensions',methods:['GET'],requestBody:'buffered',fetch(){return Response.json(extensions.snapshot(),{headers:{'cache-control':'no-store'}});}});
  ctx.effect(()=>{
    const unsubscribe=extensions.subscribe(()=>{queueMicrotask(()=>{if(!controller.signal.aborted)void synchronize().catch(()=>{});});});
    return ()=>{unsubscribe();controller.abort();};
  });
}
