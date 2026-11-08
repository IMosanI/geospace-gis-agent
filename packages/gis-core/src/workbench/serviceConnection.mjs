import {withDeadline} from './requestDeadline.mjs';
export async function serviceStatus(signal, timeoutMs = 8000) {
  return withDeadline(async activeSignal => {
    const response = await fetch('/api/geospace/status', {signal:activeSignal, cache:'no-store'});
    if (response.status === 401 || response.status === 403) throw new Error('DSH登录已失效，请重新登录宿主后再连接。');
    if (response.status === 404) throw new Error('GIS插件诊断接口尚未加载，请安装新版并完全退出DSH（包括托盘）后重开。');
    if (!response.ok) throw new Error('无法读取GIS连接状态，请检查DSH是否正常运行。');
    let status;
    try { status = await response.json(); } catch { throw new Error('GIS插件返回格式不正确，请确认已重新启动DSH。'); }
    if (!['starting','ready','degraded','unavailable','upgrade_required','incompatible'].includes(status?.state)) throw new Error('GIS插件诊断版本不匹配，请更新插件并重启DSH。');
    return status;
  }, signal, timeoutMs);
}

export async function connectService(signal,{restart=false,onStatus=()=>{},timeoutMs=60000,pollMs=400}={}){
  return withDeadline(async active=>{
    if(restart){
      const response=await fetch('/api/geospace/runtime/start',{method:'POST',signal:active});
      if(!response.ok&&response.status!==404)throw new Error('无法启动内置GIS服务，请查看GIS服务检查。');
      await response.body?.cancel();
    }
    while(true){
      const status=await serviceStatus(active);onStatus(status);
      if(status.state!=='starting')return status;
      await new Promise((accept,reject)=>{
        const abort=()=>{clearTimeout(timer);reject(active.reason);};
        const timer=setTimeout(()=>{active.removeEventListener('abort',abort);accept();},pollMs);
        active.addEventListener('abort',abort,{once:true});if(active.aborted)abort();
      });
    }
  },signal,timeoutMs);
}
