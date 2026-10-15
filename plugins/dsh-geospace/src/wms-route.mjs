// DSH authenticates this exact image route. The caller supplies project/layer
// references and an XYZ coordinate, never an upstream URL or vendor parameters.
export function wmsTileRoute(api,{fetcher=fetch}={}){
 return {path:'/api/geospace/wms',methods:['GET'],requestBody:'buffered',async fetch(request){
  try{
   const query=new URL(request.url).searchParams,allowed=['project_id','layer_id','version','style','z','x','y','epoch'];
   if([...query.keys()].some(key=>!allowed.includes(key))||allowed.some(key=>query.getAll(key).length!==1))throw new Error('invalid WMS image query');
   const project=query.get('project_id'),layer=query.get('layer_id'),version=query.get('version'),style=query.get('style');
   if(![project,layer].every(value=>/^[A-Za-z0-9-]{1,128}$/.test(value))||!version||version.length>128||style.length>500)throw new Error('invalid WMS resource reference');
   const tile={version,style};for(const key of ['z','x','y']){const raw=query.get(key);if(!/^\d{1,8}$/.test(raw))throw new Error('invalid WMS tile coordinate');tile[key]=Number(raw);}
   if(tile.z>22||tile.x>=2**tile.z||tile.y>=2**tile.z)throw new Error('WMS tile outside zoom grid');
   if(!/^\d{1,9}$/.test(query.get('epoch')))throw new Error('invalid WMS connection epoch');
   const upstream=api.origin+'/v1/projects/'+project+'/layers/'+layer+'/wms/tile',options={method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(tile),signal:request.signal,redirect:'error'};
   let response=await fetcher(upstream,options);
   // Public WMS servers can time out on an initial concurrent tile batch.
   // Retry one read-only tile on 502 only; invalid/stale references stay errors.
   if(response.status===502&&!request.signal.aborted){await response.body?.cancel();response=await fetcher(upstream,options);}
   if(!response.ok){const reply=await response.json();return Response.json({error:typeof reply.detail==='string'?reply.detail:'WMS image unavailable'},{status:response.status});}
   if(response.headers.get('content-type')?.split(';')[0]!=='image/png')throw new Error('WMS proxy returned a non-PNG response');
   const reader=response.body.getReader(),chunks=[];let size=0;
   try{for(;;){const item=await reader.read();if(item.done)break;size+=item.value.byteLength;if(size>4*1024*1024){await reader.cancel();throw new Error('WMS image exceeds 4 MiB');}chunks.push(item.value);}}finally{reader.releaseLock();}
   return new Response(Buffer.concat(chunks.map(value=>Buffer.from(value)),size),{headers:{'content-type':'image/png','cache-control':'private, max-age=60','x-content-type-options':'nosniff'}});
  }catch(error){if(request.signal.aborted)throw error;return Response.json({error:error.message||'WMS image unavailable'},{status:400});}
 }};
}
