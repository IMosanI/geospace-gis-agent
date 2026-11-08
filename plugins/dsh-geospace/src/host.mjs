import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {clientFor,registerCore,createManagedRuntime,resolveRuntimeRoot,NativeExtensions,createSynchronizer,coreCapabilities} from '@geospace/gis-core/server';
const clientVersion=JSON.parse(readFileSync(new URL('../package.json',import.meta.url),'utf8')).version;
import Schema from '@deepseek-ai/schemastery';
import {homedir} from 'node:os';
import {join} from 'node:path';
import {registerAssistant} from './assistant-host.mjs';
export const inject=['connection'];
export const Config=Schema.object({serviceMode:Schema.union(['auto','bundled','external']).default('auto').description('auto保留已有地址；bundled使用内置服务；external连接已有服务'),backendUrl:Schema.string().description('已有GIS服务地址；auto模式填写后沿用外接服务'),dataDirectory:Schema.string().default(join(homedir(),'.geospace','gis-data')).description('内置GIS工程与资源目录；升级插件时保留'),runtimeRoot:Schema.string().description('独立 GIS 运行包目录，包含 manifest.json；留空自动查找用户目录 ~/.geospace/runtimes/平台'),qgisExecutable:Schema.string().description('可选：宿主上的 qgis_process 可执行文件或官方启动脚本绝对路径；例如 E:/QGIS/bin/qgis_process-qgis.bat'),workspaceRoot:Schema.string().default(join(homedir(),'.geospace','workspaces')).description('GIS助手独立工作目录')});
export function serviceSelection(config={},env=process.env){return env.GEOSPACE_BACKEND_URL||(config.serviceMode==='bundled'?undefined:config.backendUrl);}
export const meta={title:'GeoSpace GIS',description:'GIS工作台与可独立启停的分析、数据和助手组件'};
export {registerCore};
export async function apply(ctx,config={}){
  const extensions=new NativeExtensions();
  const controller=new AbortController();
  let synchronize;
  const configured=serviceSelection(config);
  const runtime=configured||config.serviceMode==='external'?null:await createManagedRuntime({runtimeRoot:await resolveRuntimeRoot(config.runtimeRoot,{legacyRoot:fileURLToPath(new URL('../dist/runtime/'+process.platform+'-'+process.arch+'/',import.meta.url))}),qgisExecutable:config.qgisExecutable,dataDirectory:config.dataDirectory||join(homedir(),'.geospace','gis-data')});
  const api=clientFor(configured||runtime?.origin,{beforeCall:async(call,signal)=>{await runtime?.ready(signal);if(call.path!=='/v1/system/status')await synchronize(signal);}});
  synchronize=createSynchronizer(extensions,api.origin,controller.signal);
  ctx.effect(()=>extensions.activateMany(coreCapabilities),'geospace core capabilities');
  ctx.provide('geospaceExtensions',{extensions,api,config,registerAssistant:child=>registerAssistant(child,config,api)});
  registerCore(ctx,api,{runtime,clientVersion});
  if(runtime)ctx.effect(()=>{void runtime.start().catch(()=>{});return ()=>runtime.stop();},'geospace bundled runtime');
  ctx.connection.fetch.register({path:'/api/geospace/extensions',methods:['GET'],requestBody:'buffered',fetch(){return Response.json(extensions.snapshot(),{headers:{'cache-control':'no-store'}});}});
  ctx.effect(()=>{
    const unsubscribe=extensions.subscribe(()=>{queueMicrotask(()=>{if(!controller.signal.aborted)void synchronize().catch(()=>{});});});
    return ()=>{unsubscribe();controller.abort();};
  });
}
