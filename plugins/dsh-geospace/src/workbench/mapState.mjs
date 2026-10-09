function boundedWait(promise,signal,deadline) {
 return new Promise((resolve,reject)=>{
  let settled=false,timer;
  const finish=(error,value)=>{if(settled)return;settled=true;clearTimeout(timer);signal?.removeEventListener('abort',abort);if(error)reject(error);else resolve(value);};
  const abort=()=>finish(new Error('地图已关闭或工程已切换'));
  if(signal?.aborted){abort();return;}
  signal?.addEventListener('abort',abort,{once:true});
  timer=setTimeout(()=>finish(new Error('等待图层预览超时，请在加载完成后重试')),Math.max(0,deadline-Date.now()));
  Promise.resolve(promise).then(value=>finish(null,value),error=>finish(error));
 });
}
export class MapSyncGate {
 constructor(){this.epoch=0;this.closed=false;this.pending=Promise.resolve();this.changed=new Promise(resolve=>{this.notify=resolve;});this.ready=new Promise(resolve=>{this.release=resolve;});}
 advance(){const notify=this.notify;this.changed=new Promise(resolve=>{this.notify=resolve;});notify();}
 run(operation){if(this.closed)return;this.epoch++;this.pending=Promise.resolve(operation);this.pending.catch(()=>{});this.advance();return this.pending;}
 markReady(){this.release();}
 close(){this.closed=true;this.release();this.advance();}
 async wait({signal,timeout=10000}={}) {
  const deadline=Date.now()+timeout;
  await boundedWait(this.ready,signal,deadline);
  for(;;){
   if(this.closed||signal?.aborted)throw new Error('地图已关闭或工程已切换');
   const epoch=this.epoch;
   try{await boundedWait(Promise.race([this.pending,this.changed]),signal,deadline);}catch(error){if(epoch===this.epoch||signal?.aborted||this.closed||Date.now()>=deadline)throw error;continue;}
   if(this.closed||signal?.aborted)throw new Error('地图已关闭或工程已切换');
   if(epoch===this.epoch)return epoch;
  }
 }
}
export function createFitController() {
 let consumed=null;
 return {fit(id,bounds,ready,apply){
  if(!id){consumed=null;return false;}
  if(id===consumed||!bounds||!ready)return false;
  consumed=id;apply(bounds);return true;
 }};
}
