import {probeService,CORE_VERSION} from './service-status.mjs';
import {wasmAssetRoute} from './wasm-asset-route.mjs';
import {projectPackageRoute} from './project-package-route.mjs';
import {wmsTileRoute} from './wms-route.mjs';
const resourceId=/^[A-Za-z0-9-]{1,128}$/;

// Resolve only an original retained by this layer's managed upload. Package
// restores carry foreign provenance, not a local link to the source bytes.
function managedOriginalPath(content){
  const p=content.descriptor?.provenance;
  if(p?.kind!=='uploaded_file'||p.package_import)return null;
  if(p.storage==='managed_original_tiff')return content.download_url.replace(/\/download\.tif$/,'/original.tif');
  if(p.storage==='managed_projected_tiff'&&p.original_managed===true&&typeof p.original_id==='string'&&resourceId.test(p.original_id))
    return '/v1/rasters/'+p.original_id+'/original.tif';
  return null;
}

function tiffAttachment(name){
  const fallback='attachment; filename="GIS-raster.tif"';
  if(typeof name!=='string'||/[/\\:\x00-\x1f\x7f]/.test(name)||!/[.]tiff?$/i.test(name))return fallback;
  const encoded=encodeURIComponent(name).replace(/['()*]/g,c=>'%'+c.charCodeAt(0).toString(16).toUpperCase());
  return fallback+"; filename*=UTF-8''"+encoded;
}

export function registerCore(ctx,api,{runtime,clientVersion=CORE_VERSION}={}){
  ctx.connection.fetch.register(projectPackageRoute(api));
  ctx.connection.fetch.register(wmsTileRoute(api));
  ctx.connection.fetch.register(wasmAssetRoute());
  ctx.connection.fetch.register({path:'/api/geospace/status', methods:['GET'], requestBody:'buffered', async fetch(request) {
    const managed=runtime?.info();
    if(managed&&managed.state!=='ready')return Response.json({plugin_version:clientVersion,backend_origin:api.origin,state:managed.state==='starting'?'starting':'unavailable',code:managed.state==='starting'?'runtime_starting':'runtime_failed',message:managed.message,runtime:managed});
    return Response.json({...await probeService(api, request.signal, {clientVersion}),runtime:managed||{mode:'external'}});
  }});
  if(runtime)ctx.connection.fetch.register({path:'/api/geospace/runtime/start',methods:['POST'],requestBody:'buffered',fetch(){void runtime.start().catch(()=>{});return Response.json(runtime.info());}});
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
      const expectedKeys=['expected_kind','expected_id','expected_version'];
      if([...query.keys()].some(key=>!['project_id','layer_id','variant',...expectedKeys].includes(key))||query.getAll('variant').length>1||(query.has('variant')&&query.get('variant')!=='original'))throw new Error('invalid GIS download query');
      const original=query.get('variant')==='original';
      const projectId=query.get('project_id'),layerId=query.get('layer_id');
      if(query.getAll('project_id').length!==1||query.getAll('layer_id').length!==1||!projectId||!layerId||![projectId,layerId].every(id=>resourceId.test(id)))throw new Error('invalid GIS download reference');
      const guarded=expectedKeys.some(key=>query.has(key));
      const expected=guarded?{kind:query.get('expected_kind'),id:query.get('expected_id'),version:query.get('expected_version')}:null;
      if(guarded&&(expectedKeys.some(key=>query.getAll(key).length!==1)||!['raster','artifact'].includes(expected.kind)||!resourceId.test(expected.id||'')||!/^(?:sha256:)?[0-9a-fA-F]{64}$/.test(expected.version||'')))throw new Error('invalid expected GIS raster resource');
      const content=await api.data({path:'/v1/projects/'+projectId+'/layers/'+layerId+'/content'},request.signal);
      // Bind the stream to the same immutable resource that produced this
      // content response, rather than resolving a newly rebound layer again.
      if(expected&&(!content.resource||content.resource.kind!==expected.kind||content.resource.id!==expected.id||content.resource.version!==expected.version))return Response.json({error:'GIS layer resource changed; refresh the result'}, {status:409});
      if(content.kind!=='raster'||typeof content.download_url!=='string')throw new Error('layer has no raster original');
      const path=original?managedOriginalPath(content):content.download_url;
      if(!path)return Response.json({error:'GIS original unavailable'},{status:404});
      const response=await api.stream({path},request.signal);
      if(!response.ok){await response.body?.cancel();return Response.json({error:'GIS original unavailable'},{status:response.status});}
      const headers={'content-type':'image/tiff','content-disposition':tiffAttachment(original?content.descriptor?.provenance?.filename:null),'cache-control':'no-store'};
      const length=response.headers.get('content-length');if(length&&/^\d+$/.test(length))headers['content-length']=length;
      return new Response(response.body,{status:200,headers});
    }catch(error){if(request.signal.aborted)throw error;return Response.json({error:error.message||'GIS download unavailable'},{status:400});}
  }});
}
