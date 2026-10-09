// The render completion and cancellation belong to this map instance only.
export function openLayersPng(map,{signal,timeout=10000,background='white'}={}) {
 return new Promise((resolve,reject)=>{
  let timer,settled=false,converting=false;
  const stop=()=>{clearTimeout(timer);map.un('rendercomplete',complete);signal?.removeEventListener('abort',abort);};
  const finish=(blob,error)=>{if(settled)return;settled=true;stop();error?reject(error):resolve(blob);};
  const abort=()=>finish(null,new Error('地图已关闭或工程已切换'));
  function complete(){
   if(settled||converting)return;converting=true;
   try{
    const size=map.getSize();if(!size?.every(v=>Number.isFinite(v)&&v>0))throw new Error('地图画布尚未准备好');
    const canvas=document.createElement('canvas');canvas.width=size[0];canvas.height=size[1];const context=canvas.getContext('2d');if(!context)throw new Error('地图画布不可用');
    context.fillStyle=background;context.fillRect(0,0,canvas.width,canvas.height);
    for(const source of map.getViewport().querySelectorAll('.ol-layer canvas')){
     if(!source.width||!source.height)continue;
     context.globalAlpha=Number(source.parentElement.style.opacity||source.style.opacity||1);
     const transform=source.style.transform;
     if(transform){const matrix=new DOMMatrix(transform);context.setTransform(matrix.a,matrix.b,matrix.c,matrix.d,matrix.e,matrix.f);}
     else context.setTransform(source.style.width?parseFloat(source.style.width)/source.width:1,0,0,source.style.height?parseFloat(source.style.height)/source.height:1,0,0);
     context.drawImage(source,0,0);
    }
    context.setTransform(1,0,0,1,0,0);context.globalAlpha=1;
    canvas.toBlob(blob=>{if(signal?.aborted)abort();else if(blob)finish(blob);else finish(null,new Error('地图PNG生成失败'));},'image/png');
   }catch(error){finish(null,new Error('地图导出失败：'+error.message+'，请检查图层和底图跨域权限'));}
  }
  if(signal?.aborted){abort();return;}
  signal?.addEventListener('abort',abort,{once:true});map.on('rendercomplete',complete);
  timer=setTimeout(()=>finish(null,new Error('等待地图绘制超时，请检查图层和底图加载状态')),timeout);
  map.renderSync();
 });
}
