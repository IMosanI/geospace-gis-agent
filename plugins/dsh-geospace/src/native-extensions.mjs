import definitions from '../../../backend/app/extension_contract.json' with {type:'json'};
export {definitions};
export const componentService=id=>'geospaceComponent_'+id.replaceAll('.','_');

export class NativeExtensions {
  revision=0;
  active=new Map();
  listeners=new Set();
  activate(id){
    if(!definitions.some(value=>value.id===id))throw new Error('Unknown GIS component');
    if(this.active.has(id))throw new Error('GIS component already active');
    const owner=Symbol(id);this.active.set(id,owner);this.changed();
    return ()=>{if(this.active.get(id)!==owner)return;this.active.delete(id);this.changed();};
  }
  changed(){this.revision++;for(const listener of this.listeners)listener();}
  subscribe(listener){this.listeners.add(listener);return ()=>this.listeners.delete(listener);}
  snapshot(){
    const enabled=id=>this.active.has(id)&&(definitions.find(value=>value.id===id)?.dependencies||[]).every(enabled);
    return {revision:this.revision,extensions:definitions.map(value=>({...value,enabled:enabled(value.id)}))};
  }
}

// One in-flight state generation. A component change during a sync is applied
// before the waiting GIS request can be forwarded. DSH owns saved selection.
export function createSynchronizer(extensions,origin,lifetimeSignal){
  let acknowledged=-1,inflight=null;
  async function synchronize(){
    while(acknowledged!==extensions.revision){
      const snapshot=extensions.snapshot();
      const signal=AbortSignal.any([lifetimeSignal,AbortSignal.timeout(5000)]);
      const response=await fetch(origin+'/v1/system/extensions',{method:'POST',redirect:'error',signal,headers:{'content-type':'application/json'},body:JSON.stringify({disabled:snapshot.extensions.filter(value=>!value.enabled).map(value=>value.id)})});
      if(!response.ok){await response.body?.cancel();throw new Error(response.status===404?'请将GIS服务更新到0.15.0或更新版本，再使用原生组件开关。':'GIS组件状态同步失败，请检查GIS服务后重试。');}
      await response.body?.cancel();acknowledged=snapshot.revision;
    }
  }
  return async signal=>{
    if(signal?.aborted)throw signal.reason;
    lifetimeSignal.throwIfAborted();
    if(!inflight)inflight=synchronize().finally(()=>{inflight=null;});
    await inflight;
    if(signal?.aborted)throw signal.reason;
  };
}
