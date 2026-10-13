import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import contract from '../../../backend/app/browser_wasm_contract.json' with {type:'json'};
/** DSH authenticates this exact route. No paths, engines or URLs from the caller. */
export function wasmAssetRoute({read=()=>readFile(new URL('../dist/engines/'+contract.asset.file,import.meta.url))}={}){
  let cached;
  return {path:contract.asset.route,methods:['GET'],requestBody:'buffered',async fetch(request){
    if(new URL(request.url).search)return Response.json({error:'engine route takes no parameters'},{status:400});
    try{
      request.signal.throwIfAborted();
      if(!cached){const data=await read();if(data.length!==contract.asset.bytes||createHash('sha256').update(data).digest('hex')!==contract.asset.sha256)throw new Error('invalid packaged engine');cached=data;}
      request.signal.throwIfAborted();
      return new Response(cached,{headers:{'content-type':'application/wasm','content-length':String(cached.length),'cache-control':'private, max-age=3600','x-content-type-options':'nosniff'}});
    }catch(error){if(request.signal.aborted)throw error;return Response.json({error:'packaged WASM engine unavailable; rebuild or reinstall plugin'},{status:503});}
  }};
}
