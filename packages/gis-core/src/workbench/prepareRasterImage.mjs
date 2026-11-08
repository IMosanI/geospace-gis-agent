// Only a decoded source can replace an existing raster without an empty frame.
export function prepareRasterImage(source,extent,signal,{timeout=30000,projection=source.getProjection(),resolution=1,pixelRatio=1}={}) {
 return new Promise((resolve,reject)=>{
  const image=source.getImage(extent,resolution,pixelRatio,projection);if(!image){reject(new Error('栅格预览范围无效'));return;}
  let timer,settled=false;
  const finish=error=>{if(settled)return;settled=true;clearTimeout(timer);image.removeEventListener('change',change);signal?.removeEventListener('abort',abort);error?reject(error):resolve(image);};
  const abort=()=>finish(new Error('地图已关闭或图层已更新'));
  const change=()=>{const state=image.getState();if(state===2)finish();else if(state===3||state===4)finish(new Error('栅格预览图像加载失败'));};
  if(signal?.aborted){abort();return;}
  image.addEventListener('change',change);signal?.addEventListener('abort',abort,{once:true});timer=setTimeout(()=>finish(new Error('栅格预览图像加载超时')),timeout);
  image.load();change();
 });
}
