// Map canvas export owns its listeners and cannot outlive the current map.
export function waitForMapIdle(map,{signal,timeout=10000}={}) {
 return new Promise((resolve,reject)=>{
  let timer;
  const stop=()=>{clearTimeout(timer);map.off('idle',idle);map.off('error',error);signal?.removeEventListener('abort',abort);};
  const fail=message=>{stop();reject(new Error(message));};
  const idle=()=>{stop();resolve();};
  const error=()=>fail('地图资源未加载完成，请检查底图或图层后重试');
  const abort=()=>fail('地图已关闭或工程已切换');
  if(signal?.aborted){abort();return;}
  map.on('idle',idle);map.on('error',error);signal?.addEventListener('abort',abort,{once:true});
  timer=setTimeout(()=>fail('等待地图绘制超时，请在地图加载完成后重试'),timeout);
  if(map.loaded()&&!map.isMoving())idle();else map.triggerRepaint();
 });
}
export async function mapPng(map,options={}) {
 await waitForMapIdle(map,options);
 if(options.signal?.aborted)throw new Error('地图已关闭或工程已切换');
 const canvas=map.getCanvas();
 if(!canvas?.width||!canvas.height)throw new Error('地图画布尚未准备好');
 return new Promise((resolve,reject)=>{
  let settled=false,timer;
  const finish=(value,error)=>{if(settled)return;settled=true;clearTimeout(timer);options.signal?.removeEventListener('abort',abort);if(error)reject(error);else resolve(value);};
  const abort=()=>finish(null,new Error('地图已关闭或工程已切换'));
  options.signal?.addEventListener('abort',abort,{once:true});
  timer=setTimeout(()=>finish(null,new Error('地图图像生成超时')),(options.timeout||10000));
  try {canvas.toBlob(blob=>{if(options.signal?.aborted){abort();return;}if(!blob||blob.type!=='image/png')finish(null,new Error('未能生成PNG，请检查地图资源跨域权限'));else finish(blob);},'image/png');}
  catch {finish(null,new Error('地图导出失败，请检查底图或图层跨域权限'));}
 });
}
export function mapFilename(name) {
 const clean=String(name||'GIS地图').replace(/[<>:"/|?*]/g,'_').replaceAll(String.fromCharCode(92),'_').replace(/[. ]+$/,'').slice(0,100);
 return (clean||'GIS地图')+'.png';
}
