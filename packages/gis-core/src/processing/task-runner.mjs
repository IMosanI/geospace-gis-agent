/** Execute one explicitly authorized durable task; the service owns its identity. */
export async function runBrowserTask({projectId,taskId,api,compute,signal,onPhase=()=>{},heartbeatMs=5000}){
 const root='/v1/projects/'+projectId+'/tasks/'+taskId,abort=new AbortController();
 const cancel=()=>abort.abort(signal?.reason||new DOMException('执行已中断','AbortError'));
 signal?.addEventListener('abort',cancel,{once:true});if(signal?.aborted)cancel();
 let token,timer,done=false,heartbeatBusy=false;
 async function heartbeat(){
  if(done||heartbeatBusy)return;heartbeatBusy=true;
  try{const r=await api('POST',root+'/browser/heartbeat',{lease_token:token},abort.signal,10000);if(!r.active&&r.task.status!=='succeeded')abort.abort(new DOMException('任务已取消或执行权已失效','AbortError'));}
  catch(e){if(!done)abort.abort(e);}
  finally{heartbeatBusy=false;if(!done)timer=setTimeout(heartbeat,heartbeatMs);}
 }
 try{
  abort.signal.throwIfAborted();onPhase('claiming');const claim=await api('POST',root+'/browser/claim',{},abort.signal,10000);token=claim.lease_token;
  timer=setTimeout(heartbeat,heartbeatMs);onPhase('loading');const job=await api('POST',root+'/browser/input',{lease_token:token},abort.signal,30000);
  abort.signal.throwIfAborted();onPhase('calculating');const result=await compute(job,abort.signal);
  abort.signal.throwIfAborted();onPhase('saving');const body={lease_token:token,...result};
  // A lost response after commit is resolved using the same lease and bytes.
  let task;try{task=await api('POST',root+'/browser/result',body,abort.signal,30000);}catch(error){if(abort.signal.aborted)throw error;task=await api('POST',root+'/browser/result',body,abort.signal,10000);}
  done=true;onPhase('succeeded');return task;
 }catch(error){
  done=true;
  if(token){try{await api('POST',root+'/browser/release',{lease_token:token,outcome:abort.signal.aborted||error.status===413?'queued':'failed',error:abort.signal.aborted?undefined:String(error.message||'浏览器计算失败').slice(0,1000)},undefined,5000);}catch{ /* A disconnected execution is recovered by the existing lease expiry. */ }}
  throw error;
 }finally{done=true;clearTimeout(timer);abort.abort();signal?.removeEventListener('abort',cancel);}
}
