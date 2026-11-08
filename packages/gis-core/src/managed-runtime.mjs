import {readFile,mkdir,open,access} from 'node:fs/promises';
import {join,resolve,isAbsolute,relative} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createServer} from 'node:net';
import {spawn} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import {release,homedir} from 'node:os';

export async function resolveRuntimeRoot(explicit,{legacyRoot,env=process.env,home=homedir()}={}){
  if(explicit||env.GEOSPACE_RUNTIME_ROOT)return resolve(explicit||env.GEOSPACE_RUNTIME_ROOT);
  const shared=join(home,'.geospace','runtimes',process.platform+'-'+process.arch);
  for(const candidate of [shared,legacyRoot].filter(Boolean)){
    try{await access(join(candidate,'manifest.json'));return candidate;}catch{}
  }
  return shared;
}

export function runtimeCompatibilityProblem(minimum={},host={}){
  const platform=host.platform??process.platform;
  const before=(actual,required)=>{
    const a=actual.split('.').map(Number),b=required.split('.').map(Number);
    for(let i=0;i<Math.max(a.length,b.length);i++){if((a[i]||0)!==(b[i]||0))return (a[i]||0)<(b[i]||0);}
    return false;
  };
  if(platform==='linux'&&minimum.glibc){
    const glibc=Object.hasOwn(host,'glibc')?host.glibc:process.report.getReport().header.glibcVersionRuntime;
    if(!glibc||before(glibc,minimum.glibc))return '内置GIS需要Linux glibc '+minimum.glibc+'或更新版本；当前为'+(glibc||'非glibc环境（例如Alpine/musl）')+'。请使用受支持的系统或外接GIS服务。';
  }
  if(platform==='darwin'&&minimum.darwin&&before(host.darwin??release(),minimum.darwin))return '内置GIS需要macOS '+minimum.macos+'或更新版本。请升级系统或外接GIS服务。';
  return '';
}

async function freePort(){
  const server=createServer();
  await new Promise((accept,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',accept);});
  const port=server.address().port;await new Promise((accept,reject)=>server.close(error=>error?reject(error):accept()));return port;
}
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function packagePath(root,value){
  if(typeof value!=='string'||isAbsolute(value)||relative(root,resolve(root,value)).startsWith('..'))throw new Error('Invalid bundled runtime path');
  return resolve(root,value);
}

export async function createManagedRuntime({dataDirectory,qgisExecutable,runtimeRoot,startupTimeout=45000}={}){
  runtimeRoot=await resolveRuntimeRoot(runtimeRoot);
  const directory=resolve(dataDirectory),logPath=join(directory,'.service','bundled.log');
  let manifest,problem;
  try{
    manifest=JSON.parse(await readFile(join(runtimeRoot,'manifest.json'),'utf8'));
    if(manifest.format!==1||manifest.platform!==process.platform+'-'+process.arch)throw new Error('Runtime platform mismatch');
    packagePath(runtimeRoot,manifest.python);packagePath(runtimeRoot,manifest.backend);
  }catch{problem='当前插件包未包含适用于本机的GIS运行时，请安装对应平台 GIS 运行包到 ' + runtimeRoot + '，或设置运行包目录 / 已有 GIS 服务地址。';}
  if(!problem)problem=runtimeCompatibilityProblem(manifest.minimum);
  const port=problem?null:await freePort(),origin='http://127.0.0.1:'+(port||8768);
  let state=problem?'failed':'stopped',message=problem||'',child=null,boot=null,controller=null,closed=null,stopping=null;
  const info=()=>({mode:'bundled',state,platform:process.platform+'-'+process.arch,runtime_root:runtimeRoot,data_directory:directory,log_path:logPath,message});
  async function stop(){
    if(stopping)return stopping;
    if(!child){controller?.abort();if(!problem)state='stopped';return;}
    state='stopping';controller?.abort();const owned=child;
    stopping=(async()=>{
      owned.stdin?.end('stop\n');
      const timeout=setTimeout(()=>{if(owned.exitCode===null&&owned.signalCode===null)owned.kill();},12000);
      try{await closed;}finally{clearTimeout(timeout);child=null;state=problem?'failed':'stopped';stopping=null;}
    })();
    return stopping;
  }
  function start(){
    if(boot&&['starting','ready'].includes(state))return boot;
    boot=(async()=>{
      if(problem)throw new Error(problem);
      if(stopping)await stopping;
      state='starting';message='正在启动插件内置GIS服务…';controller=new AbortController();
      const instance=randomUUID();
      try{
        await mkdir(join(directory,'.service'),{recursive:true});
        const log=await open(logPath,'a');
        const env={...process.env,GEOSPACE_STATE_DIR:directory,GEOSPACE_SERVICE_INSTANCE_ID:instance,PYTHONDONTWRITEBYTECODE:'1',PYTHONNOUSERSITE:'1'};
        if(qgisExecutable)env.GEOSPACE_QGIS_EXECUTABLE=qgisExecutable;
        for(const key of ['PYTHONHOME','PYTHONPATH','GDAL_DATA','GDAL_DRIVER_PATH','PROJ_LIB','PROJ_DATA'])delete env[key];
        try{child=spawn(packagePath(runtimeRoot,manifest.python),['-X','utf8','-B','-s','-m','app.managed_service','--port',String(port),'--state-dir',directory,'--instance',instance],{cwd:packagePath(runtimeRoot,manifest.backend),env,windowsHide:true,stdio:['pipe','ignore',log.fd]});}finally{await log.close();}
        let spawnError;
        child.stdin.on('error',()=>{});
        child.once('error',error=>{spawnError=error;});
        closed=new Promise(accept=>child.once('close',()=>{if(state==='ready'){state='failed';message='内置GIS服务已退出，点击重新连接可再次启动。';}accept();}));
        const owned=child,deadline=Date.now()+startupTimeout;
        while(Date.now()<deadline){
          controller.signal.throwIfAborted();
          if(spawnError||owned.exitCode!==null||owned.signalCode!==null)throw new Error('内置GIS服务启动失败，请查看运行日志；数据目录可能已被另一宿主占用。');
          try{
            const response=await fetch(origin+'/v1/system/status',{signal:AbortSignal.any([controller.signal,AbortSignal.timeout(1500)]),redirect:'error'});
            if(response.ok){
              const result=await response.json();
              if(result.service!=='geospace-gis'||result.runtime?.instance_id!==instance||result.runtime?.pid!==owned.pid)throw new Error('GIS启动实例身份不匹配。');
              if(!result.ready)throw new Error('内置GIS依赖或工程存储检查未通过，请查看运行日志。');
              state='ready';message='插件内置GIS服务已就绪。';return;
            }
            await response.body?.cancel();
          }catch(error){if(error.message.startsWith('GIS启动')||error.message.startsWith('内置GIS'))throw error;}
          await delay(150);
        }
        throw new Error('内置GIS启动超时，请查看运行日志后重新连接。');
      }catch(error){
        const failed=error.name==='AbortError'?'GIS服务启动已取消。':error.message;
        await stop();state='failed';message=failed;throw new Error(failed);
      }
    })();
    boot.catch(()=>{});return boot;
  }
  return {origin,info,start,stop,async ready(signal){signal?.throwIfAborted();await start();signal?.throwIfAborted();}};
}
