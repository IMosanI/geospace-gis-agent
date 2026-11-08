import {wasmContract as contract} from './contract.mjs';
/** Cache verified bytes only; one cancelled request cannot poison later retries. */
export function createWasmLoader({fetcher=(...args)=>fetch(...args),cryptoApi=globalThis.crypto}={}){
  let cached;
  return async signal=>{
    signal?.throwIfAborted();if(cached)return cached;
    const active=AbortSignal.any([...(signal?[signal]:[]),AbortSignal.timeout(30000)]);
    const response=await fetcher(contract.asset.route,{signal:active});
    if(!response.ok)throw new Error('WASM 引擎加载失败，请更新插件后重试');
    const length=response.headers.get('content-length');
    if(length&&Number(length)!==contract.asset.bytes){await response.body?.cancel();throw new Error('WASM 引擎大小不符');}
    const reader=response.body?.getReader();if(!reader)throw new Error('WASM 引擎响应为空');
    const buffer=new Uint8Array(contract.asset.bytes);let total=0;
    try{
      for(;;){active.throwIfAborted();const {done,value}=await reader.read();if(done)break;if(total+value.length>buffer.length)throw new Error('WASM 引擎超过大小限制');buffer.set(value,total);total+=value.length;}
    }catch(error){await reader.cancel();throw error;}
    finally{reader.releaseLock();}
    if(total!==buffer.length)throw new Error('WASM 引擎下载不完整');
    const hash=Array.from(new Uint8Array(await cryptoApi.subtle.digest('SHA-256',buffer)),b=>b.toString(16).padStart(2,'0')).join('');
    active.throwIfAborted();if(hash!==contract.asset.sha256)throw new Error('WASM 引擎校验失败，请重试');
    cached=buffer;return buffer;
  };
}
export const loadWasmAsset=createWasmLoader();
