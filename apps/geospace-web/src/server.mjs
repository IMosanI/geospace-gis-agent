import {createServer} from 'node:http';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {resolve,join,extname} from 'node:path';
import {homedir} from 'node:os';
import {Readable} from 'node:stream';
import {pipeline} from 'node:stream/promises';
import {registerCore} from '@geospace/gis-core/server';
import {clientFor} from '@geospace/gis-core/server';
import {createManagedRuntime,resolveRuntimeRoot} from '@geospace/gis-core/server';
import {NativeExtensions,components,coreCapabilities,createSynchronizer} from '@geospace/gis-core/server';
import {createAgentRuntime} from './agent-runtime.mjs';
import {modelSettings,validateModelConfig,checkModelConfig,saveModelConfig,probeModel,fetchProviderModels} from './model-config.mjs';

const appVersion=JSON.parse(await readFile(new URL('../package.json',import.meta.url),'utf8')).version;

export async function startApp({port=18780,home=join(homedir(),'.geospace','standalone'),runtimeRoot,backendUrl,modelConfig,modelConfigPath,publicRoot=fileURLToPath(new URL('../dist/public/',import.meta.url)),qgisExecutable}={}){
  home=resolve(home);await mkdir(home,{recursive:true});
  const settingsPath=modelConfigPath?resolve(modelConfigPath):join(home,'model.json');
  if(modelConfig===undefined){
    try{modelConfig=JSON.parse(await readFile(settingsPath,'utf8'));}
    catch(error){if(error.code!=='ENOENT')throw error;modelConfig={};}
  }
  const runtime=backendUrl?null:await createManagedRuntime({dataDirectory:join(home,'gis-data'),runtimeRoot:await resolveRuntimeRoot(runtimeRoot,{legacyRoot:fileURLToPath(new URL('../runtimes/'+process.platform+'-'+process.arch+'/',import.meta.url))}),qgisExecutable});
  const routes=new Map(),controller=new AbortController(),extensions=new NativeExtensions();
  extensions.activateMany(coreCapabilities);const owners=new Map();let disabled=[];
  try{disabled=JSON.parse(await readFile(join(home,'components.json'),'utf8'));}catch(error){if(error.code!=='ENOENT')throw error;}
  for(const c of components)if(!disabled.includes(c.id))owners.set(c.id,extensions.activateMany(c.capabilities));
  let synchronize;
  const api=clientFor(backendUrl||runtime.origin,{beforeCall:async(call,signal)=>{await runtime?.ready(signal);if(call.path!=='/v1/system/status')await synchronize(signal);}});
  synchronize=createSynchronizer(extensions,api.origin,controller.signal);
  registerCore({connection:{fetch:{register(route){routes.set(route.path,route);}}}},api,{runtime,clientVersion:appVersion});
  routes.set('/api/geospace/extensions',{methods:['GET'],fetch:()=>Response.json(extensions.snapshot())});
  const agent=await createAgentRuntime({api,routes,home,modelConfig});
  let origin,settingsWrites=Promise.resolve();
  const server=createServer(async(req,res)=>{
    const abort=new AbortController();res.on('close',()=>abort.abort());
    try{
      if(req.headers.host!==new URL(origin).host){res.writeHead(403).end();return;}
      if(req.headers.origin&&req.headers.origin!==origin){res.writeHead(403).end();return;}
      const url=new URL(req.url,origin),path=url.pathname;
      const body=async(limit=192*1024*1024)=>{let n=0;const parts=[];for await(const part of req){n+=part.length;if(n>limit)throw new Error('请求过大');parts.push(part);}return Buffer.concat(parts);};
      const json=async()=>JSON.parse((await body(65536)).toString()||'{}');
      const reply=value=>{res.writeHead(200,{'content-type':'application/json','cache-control':'no-store'});res.end(JSON.stringify(value));};
      if(path==='/api/app/model-config/models'){
        if(req.method!=='POST'){res.writeHead(405).end();return;}
        reply(await fetchProviderModels(await json(),abort.signal));return;
      }
      if(path==='/api/app/model-config'||path==='/api/app/model-config/test'){
        if(path.endsWith('/test')&&req.method==='POST'){
          reply(await probeModel(validateModelConfig(await json(),modelConfig),abort.signal));return;
        }
        if(path.endsWith('/model-config')&&req.method==='GET'){
          reply(modelSettings(modelConfig));return;
        }
        if(path.endsWith('/model-config')&&req.method==='PUT'){
          const value=await json();
          const operation=settingsWrites.then(async()=>{
            const next=validateModelConfig(value,modelConfig);
            await checkModelConfig(next);
            // Preserve an explicitly selected config file and retain its previous
            // contents when the SDK refuses a provider update.
            const state=await agent.reloadModelConfig(next);
            try{await saveModelConfig(settingsPath,next);}
            catch(error){await agent.reloadModelConfig(modelConfig);throw error;}
            modelConfig=next;
            return {...modelSettings(next),...state};
          });
          settingsWrites=operation.catch(()=>{});
          reply(await operation);return;
        }
        res.writeHead(405).end();return;
      }
      if(path==='/api/app/components'){
        if(req.method==='POST'){const value=await json(),c=components.find(c=>c.id===value.id);if(!c||typeof value.enabled!=='boolean')throw new Error('组件无效');if(value.enabled&&!owners.has(c.id))owners.set(c.id,extensions.activateMany(c.capabilities));else if(!value.enabled&&owners.has(c.id)){if(c.id==='assistant')await agent.cancelAll();owners.get(c.id)();owners.delete(c.id);}await writeFile(join(home,'components.json'),JSON.stringify(components.filter(c=>!owners.has(c.id)).map(c=>c.id)));await runtime?.ready();await synchronize();}
        else if(req.method!=='GET'){res.writeHead(405).end();return;}
        reply({components:components.map(c=>({...c,enabled:owners.has(c.id)}))});return;
      }
      const chat=/^\/api\/agent\/projects\/([A-Za-z0-9-]+)(?:\/(send|stop|events))?$/.exec(path);
      if(chat){
        if(!owners.has('assistant'))throw new Error('GIS 助手已停用，请在扩展管理中启用');
        const rec=await agent.open(chat[1]);
        if(chat[2]==='events'&&req.method==='GET'){
          res.writeHead(200,{'content-type':'text/event-stream','cache-control':'no-cache','connection':'keep-alive'});
          res.flushHeaders();
          let cursor=req.headers['last-event-id'],blocked=false;
          const push=()=>{
            if(res.destroyed||blocked)return;
            const update=agent.update(rec,cursor);if(!update)return;
            cursor=update.cursor;blocked=!res.write('id: '+cursor+'\ndata: '+JSON.stringify(update)+'\n\n');
          };
          res.on('drain',()=>{blocked=false;push();});
          const off=agent.subscribe(rec,push),heartbeat=setInterval(()=>{if(!res.destroyed&&!blocked)blocked=!res.write(': ping\n\n');},20000);
          res.on('close',()=>{off();clearInterval(heartbeat);});push();return;
        }
        if(chat[2]==='send'&&req.method==='POST'){const value=await json();await agent.send(rec,value.text,value.references);}
        else if(chat[2]==='stop'&&req.method==='POST')await agent.cancel(rec);
        else if(chat[2]||req.method!=='GET'){res.writeHead(405).end();return;}
        reply(req.method==='GET'?agent.snapshot(rec):{accepted:true});return;
      }
      const route=routes.get(path);
      if(route){
        if(!route.methods.includes(req.method)){res.writeHead(405).end();return;}
        const request=new Request(url,{method:req.method,headers:req.headers,signal:abort.signal,...(['GET','HEAD'].includes(req.method)?{}:{body:await body()})});
        const response=await route.fetch(request);res.writeHead(response.status,Object.fromEntries(response.headers));
        if(response.body)await pipeline(Readable.fromWeb(response.body),res);else res.end();return;
      }
      if(req.method!=='GET'){res.writeHead(404).end();return;}
      const file=path==='/'?'index.html':decodeURIComponent(path.slice(1));
      if(file.includes('..')||file.includes(String.fromCharCode(92))){res.writeHead(404).end();return;}
      const data=await readFile(join(publicRoot,file));res.writeHead(200,{'content-type':({'.html':'text/html; charset=utf-8','.js':'text/javascript','.css':'text/css','.wasm':'application/wasm'})[extname(file)]||'application/octet-stream','x-content-type-options':'nosniff'});res.end(data);
    }catch(error){if(!res.headersSent)res.writeHead(error.code==='ENOENT'?404:400,{'content-type':'application/json'});if(!res.destroyed)res.end(JSON.stringify({error:error.message}));}
  });
  try{await new Promise((done,reject)=>{server.once('error',reject);server.listen(port,'127.0.0.1',done);});}catch(error){controller.abort();await agent.close();await runtime?.stop();throw error;}origin='http://127.0.0.1:'+server.address().port;
  void runtime?.start().catch(()=>{});
  return {origin,api,agent,runtime,async close(){controller.abort();server.closeAllConnections();await new Promise(done=>server.close(done));await agent.close();await runtime?.stop();}};
}
if(process.argv[1]&&fileURLToPath(import.meta.url)===resolve(process.argv[1])){
  const app=await startApp({port:Number(process.env.GEOSPACE_PORT||18780),home:process.env.GEOSPACE_HOME,runtimeRoot:process.env.GEOSPACE_RUNTIME_ROOT,backendUrl:process.env.GEOSPACE_BACKEND_URL,qgisExecutable:process.env.GEOSPACE_QGIS_EXECUTABLE,modelConfigPath:process.env.GEOSPACE_MODEL_CONFIG});
  console.log('GeoSpace '+app.origin);let closing=false;for(const sig of ['SIGTERM','SIGINT'])process.on(sig,async()=>{if(closing)return;closing=true;await app.close();process.exit(0);});
}
