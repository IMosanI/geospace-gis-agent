import {desktopAgent} from './agent-desktop.mjs';
import {createServer} from 'node:http';
import {createHash,randomBytes,timingSafeEqual} from 'node:crypto';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {resolve,join,extname} from 'node:path';
import {homedir,networkInterfaces} from 'node:os';
import {Readable} from 'node:stream';
import {pipeline} from 'node:stream/promises';
import {registerCore} from '@geospace/gis-core/server';
import {clientFor} from '@geospace/gis-core/server';
import {createManagedRuntime,resolveRuntimeRoot} from '@geospace/gis-core/server';
import {NativeExtensions,components,coreCapabilities,createSynchronizer} from '@geospace/gis-core/server';
import {createAgentRuntime} from './agent-runtime.mjs';
import {createCredentialStore} from './credential-store.mjs';
import {resolveNativeWindow,patchModel,modelSettings,parseModelConfigSubmission,checkModelConfig,saveModelConfig,probeModel,fetchProviderModels} from './model-config.mjs';

const appVersion=JSON.parse(await readFile(new URL('../package.json',import.meta.url),'utf8')).version;

function timingSafeTokenEqual(a,b){
  if(typeof a!=='string'||typeof b!=='string')return false;
  const da=createHash('sha256').update(a,'utf8').digest();
  const db=createHash('sha256').update(b,'utf8').digest();
  return timingSafeEqual(da,db);
}

function parseCookies(header){
  const map=new Map();
  for(const part of String(header||'').split(';')){
    const idx=part.indexOf('=');
    if(idx===-1)continue;
    const key=part.slice(0,idx).trim();
    const val=part.slice(idx+1).trim();
    if(key)map.set(key,val);
  }
  return map;
}

function computeLanMobileUrls(host,port,isLoopback){
  if(isLoopback)return [`http://127.0.0.1:${port}/?view=mobile`];
  if(host!=='0.0.0.0'&&host!=='::')return [`http://${host}:${port}/?view=mobile`];
  const urls=[];
  const ifaces=networkInterfaces();
  for(const entries of Object.values(ifaces)){
    for(const entry of entries||[]){
      if(entry.family==='IPv4'&&!entry.internal)urls.push(`http://${entry.address}:${port}/?view=mobile`);
    }
  }
  return urls.length?urls:[`http://127.0.0.1:${port}/?view=mobile`];
}

function pairingHtmlPage(){
  return '<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GeoSpace · 设备配对</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0f172a;color:#e2e8f0;font-family:system-ui,sans-serif;padding:20px}main{width:min(400px,100%);background:#1e293b;border:1px solid #334155;border-radius:14px;padding:24px}h1{margin:0 0 8px;font-size:18px}p{margin:0 0 16px;font-size:13px;color:#94a3b8}input{width:100%;box-sizing:border-box;padding:10px 12px;border-radius:8px;border:1px solid #475569;background:#0f172a;color:#f8fafc;font-size:14px;margin-bottom:12px}button{width:100%;padding:10px 14px;border:0;border-radius:8px;background:#2563eb;color:#fff;font-weight:600;font-size:14px;cursor:pointer}#err{color:#fca5a5;margin-top:10px;font-size:12px}</style></head><body><main><h1>GeoSpace 跨平台 GIS 配对</h1><p>当前服务运行在局域网接入模式，请输入终端启动日志显示的配对令牌。</p><form id="f"><input id="t" type="password" placeholder="输入访问令牌 (access token)" required autocomplete="off"><button type="submit">验证并进入工作台</button><div id="err" role="alert"></div></form><script>document.getElementById("f").onsubmit=async e=>{e.preventDefault();const res=await fetch("/api/app/pair",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({token:document.getElementById("t").value.trim()})});if(res.ok){location.reload();}else{const d=await res.json().catch(()=>({}));document.getElementById("err").textContent=d.error||"配对令牌无效";}};</script></main></body></html>';
}

export async function startApp({port=18780,host='127.0.0.1',accessToken=null,home=join(homedir(),'.geospace','standalone'),runtimeRoot,backendUrl,modelConfig,modelConfigPath,publicRoot=fileURLToPath(new URL('../dist/public/',import.meta.url)),qgisExecutable}={}){
  const isLoopback=['127.0.0.1','localhost','::1'].includes(host);
  let effectiveToken=null;
  if(accessToken!==null&&accessToken!==undefined&&String(accessToken)!==''){
    effectiveToken=String(accessToken).trim();
    if(effectiveToken.length<8)throw new Error('accessToken must be at least 8 non-space characters');
  }else if(!isLoopback){
    effectiveToken=randomBytes(16).toString('hex');
  }
  home=resolve(home);await mkdir(home,{recursive:true});
  const credentialStore=await createCredentialStore(home);
  const settingsPath=modelConfigPath?resolve(modelConfigPath):join(home,'model.json');
  if(modelConfig===undefined){
    try{modelConfig=JSON.parse(await readFile(settingsPath,'utf8'));}
    catch(error){if(error.code!=='ENOENT')throw error;modelConfig={};}
  }
  await resolveNativeWindow(modelConfig,credentialStore);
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
  const desktop=desktopAgent(api);
  const agent=await createAgentRuntime({api,routes,home,modelConfig,credentialStore});
  let origin,boundPort=port,lanUrls=[],settingsWrites=Promise.resolve();
  const metrics={started_at:new Date().toISOString(),total_requests:0,api_requests:0,proxy_requests:0,agent_requests:0,rejected_401:0,rejected_403:0,errors_5xx:0,proxy_latency_sum_ms:0,proxy_latency_count:0};
  const getMetrics=()=>({...metrics,avg_proxy_ms:metrics.proxy_latency_count?Number((metrics.proxy_latency_sum_ms/metrics.proxy_latency_count).toFixed(2)):0});
  const server=createServer(async(req,res)=>{
    const abort=new AbortController();res.on('close',()=>abort.abort());
    metrics.total_requests+=1;
    try{
      if(isLoopback){
        if(req.headers.host!==new URL(origin).host){metrics.rejected_403+=1;res.writeHead(403).end();return;}
        if(req.headers.origin&&req.headers.origin!==origin){metrics.rejected_403+=1;res.writeHead(403).end();return;}
      }else{
        let parsedHost;
        try{parsedHost=new URL('http://'+String(req.headers.host||''));}catch{parsedHost=null;}
        if(!parsedHost||!parsedHost.hostname||parsedHost.username||parsedHost.password||(parsedHost.port||'80')!==String(boundPort)){
          metrics.rejected_403+=1;res.writeHead(403).end();return;
        }
        if(req.headers.origin){
          let parsedOrigin;
          try{parsedOrigin=new URL(req.headers.origin);}catch{parsedOrigin=null;}
          if(!parsedOrigin||parsedOrigin.host!==req.headers.host){metrics.rejected_403+=1;res.writeHead(403).end();return;}
        }
      }
      const reqOrigin=isLoopback?origin:'http://'+req.headers.host;
      const url=new URL(req.url,reqOrigin),path=url.pathname;
      const body=async(limit=192*1024*1024)=>{let n=0;const parts=[];for await(const part of req){n+=part.length;if(n>limit)throw new Error('请求过大');parts.push(part);}return Buffer.concat(parts);};
      const json=async()=>JSON.parse((await body(65536)).toString()||'{}');
      const reply=value=>{res.writeHead(200,{'content-type':'application/json','cache-control':'no-store'});res.end(JSON.stringify(value));};
      if(effectiveToken){
        const publicAsset=req.method==='GET'&&(path==='/manifest.webmanifest'||path==='/mobile-icon.svg');
        if(!publicAsset){
          if(path==='/api/app/pair'&&req.method==='POST'){
            const payload=await json();
            if(!timingSafeTokenEqual(String(payload?.token||''),effectiveToken)){
              metrics.rejected_401+=1;
              res.writeHead(401,{'content-type':'application/json'});res.end(JSON.stringify({error:'配对令牌无效'}));return;
            }
            res.writeHead(200,{'content-type':'application/json','set-cookie':`geospace_session=${effectiveToken}; HttpOnly; SameSite=Lax; Path=/`,'cache-control':'no-store'});
            res.end(JSON.stringify({authenticated:true}));return;
          }
          if(req.method==='GET'&&url.searchParams.has('token')){
            const queryToken=url.searchParams.get('token')||'';
            if(timingSafeTokenEqual(queryToken,effectiveToken)){
              url.searchParams.delete('token');
              const clean=url.pathname+(url.search||'');
              res.writeHead(302,{location:clean,'set-cookie':`geospace_session=${effectiveToken}; HttpOnly; SameSite=Lax; Path=/`,'cache-control':'no-store'});
              res.end();return;
            }
          }
          const authHeader=String(req.headers.authorization||'');
          const bearer=authHeader.startsWith('Bearer ')?authHeader.slice(7).trim():'';
          const cookieToken=parseCookies(req.headers.cookie).get('geospace_session')||'';
          if(!timingSafeTokenEqual(bearer,effectiveToken)&&!timingSafeTokenEqual(cookieToken,effectiveToken)){
            metrics.rejected_401+=1;
            if(path.startsWith('/api/')){
              res.writeHead(401,{'content-type':'application/json'});res.end(JSON.stringify({error:'未授权访问，请提供有效的配对令牌 (access token)'}));return;
            }
            res.writeHead(401,{'content-type':'text/html; charset=utf-8','cache-control':'no-store'});res.end(pairingHtmlPage());return;
          }
        }
      }
      if(path.startsWith('/api/'))metrics.api_requests+=1;
      const nativeArchive=/^\/api\/agent\/native\/([a-zA-Z0-9-]{1,128})$/.exec(path);
      if(nativeArchive){
        if(req.method!=='POST'||req.headers.origin!==reqOrigin||!owners.has('assistant')){
          res.writeHead(403).end();return;
        }
        const params=JSON.parse(new URLSearchParams((await body(131072)).toString()).get('study')||'{}');
        await api.prepare(abort.signal);
        const upstream=await fetch(api.origin+'/v1/projects/'+nativeArchive[1]+'/spatial-archive',{
          method:'POST',signal:abort.signal,redirect:'error',headers:{'content-type':'application/json'},
          body:JSON.stringify({...params,action:'bundle',resolution:'native',include_project:false})});
        if(!upstream.ok){
          res.writeHead(upstream.status,{'content-type':'text/plain; charset=utf-8'});
          res.end((await upstream.text()).slice(0,1000));return;
        }
        res.writeHead(200,{'content-type':'application/zip','cache-control':'no-store',
          'content-disposition':'attachment; filename="GeoSpace-native.zip"'});
        await pipeline(Readable.fromWeb(upstream.body),res);return;
      }
      if(path==='/api/agent/desktop'){
        if(!isLoopback||req.method!=='POST'||req.headers.origin!==origin||req.headers['x-geospace-desktop']!=='1'||!owners.has('assistant')){
          res.writeHead(403).end();return;
        }
        reply(await desktop(await json(),origin,abort.signal));return;
      }
      if(path==='/api/app/access-info'&&req.method==='GET'){
        reply({mode:isLoopback?'loopback':'lan',host,port:boundPort,origin:reqOrigin,token_required:Boolean(effectiveToken),mobile_urls:lanUrls,...(effectiveToken?{pairing_urls:lanUrls.map(u=>`${u}&token=${effectiveToken}`)}:{})});return;
      }
      if(path==='/api/app/gateway-metrics'&&req.method==='GET'){
        reply(getMetrics());return;
      }
      if(path==='/api/app/model-config/models'){
        if(req.method!=='POST'){res.writeHead(405).end();return;}
        reply(await fetchProviderModels(await json(),abort.signal,credentialStore));return;
      }
      if(path==='/api/app/model-config'||path==='/api/app/model-config/test'){
        if(path.endsWith('/test')&&req.method==='POST'){
          const {config:candidate,secretOps}=parseModelConfigSubmission(await json(),modelConfig,credentialStore);
          const transientStore=credentialStore.withOverlay(secretOps);
          await resolveNativeWindow(candidate,transientStore);
          reply(await probeModel(candidate,abort.signal,transientStore));return;
        }
        if(path.endsWith('/model-config')&&req.method==='GET'){
          reply(modelSettings(modelConfig,credentialStore));return;
        }
        if(path.endsWith('/model-config')&&['PUT','PATCH'].includes(req.method)){
          const value=await json();
          const operation=settingsWrites.then(async()=>{
            const {config:next,secretOps}=req.method==='PATCH'?patchModel(value,modelConfig):parseModelConfigSubmission(value,modelConfig,credentialStore);
            const previewStore=credentialStore.withOverlay(secretOps);
            await resolveNativeWindow(next,previewStore);
            await checkModelConfig(next,previewStore);
            // Preserve an explicitly selected config file and retain its previous
            // secrets and contents when the SDK or disk write fails.
            const previousSecrets=credentialStore.snapshot();
            const secretsChanged=await credentialStore.apply(secretOps);
            let state;
            try{
              state=await agent.reloadModelConfig(next);
              await saveModelConfig(settingsPath,next);
            }catch(error){
              if(secretsChanged)await credentialStore.restore(previousSecrets);
              await agent.reloadModelConfig(modelConfig);
              throw error;
            }
            modelConfig=next;
            return {...modelSettings(next,credentialStore),...state};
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
      const chat=/^\/api\/agent\/projects\/([A-Za-z0-9-]+)(?:\/(send|stop|events|answer))?$/.exec(path);
      if(chat){
        metrics.agent_requests+=1;
        if(!owners.has('assistant'))throw new Error('GIS 助手已停用，请在扩展管理中启用');
        const rec=await agent.open(chat[1],url.searchParams.get('thread')||'');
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
        if(chat[2]==='send'&&req.method==='POST'){const value=await json();await agent.send(rec,value.text,value.references,value.plan,value.study);}
        else if(chat[2]==='answer'&&req.method==='POST'){const value=await json();await agent.answer(rec,value);}
        else if(chat[2]==='stop'&&req.method==='POST')await agent.cancel(rec);
        else if(chat[2]||req.method!=='GET'){res.writeHead(405).end();return;}
        reply(req.method==='GET'?agent.snapshot(rec):{accepted:true});return;
      }
      const route=routes.get(path);
      if(route){
        if(!route.methods.includes(req.method)){res.writeHead(405).end();return;}
        metrics.proxy_requests+=1;const t0=performance.now();
        const request=new Request(url,{method:req.method,headers:req.headers,signal:abort.signal,...(['GET','HEAD'].includes(req.method)?{}:{body:await body()})});
        const response=await route.fetch(request);
        metrics.proxy_latency_sum_ms+=performance.now()-t0;metrics.proxy_latency_count+=1;
        res.writeHead(response.status,Object.fromEntries(response.headers));
        if(response.body)await pipeline(Readable.fromWeb(response.body),res);else res.end();return;
      }
      if(req.method!=='GET'){res.writeHead(404).end();return;}
      const file=path==='/'?'index.html':decodeURIComponent(path.slice(1));
      if(file.includes('..')||file.includes(String.fromCharCode(92))){res.writeHead(404).end();return;}
      const data=await readFile(join(publicRoot,file));res.writeHead(200,{'content-type':({'.html':'text/html; charset=utf-8','.js':'text/javascript','.css':'text/css','.wasm':'application/wasm','.webmanifest':'application/manifest+json; charset=utf-8','.svg':'image/svg+xml','.png':'image/png'})[extname(file)]||'application/octet-stream','x-content-type-options':'nosniff'});res.end(data);
    }catch(error){if(error.code!=='ENOENT')metrics.errors_5xx+=1;if(!res.headersSent)res.writeHead(error.code==='ENOENT'?404:400,{'content-type':'application/json'});if(!res.destroyed)res.end(JSON.stringify({error:error.message}));}
  });
  try{await new Promise((done,reject)=>{server.once('error',reject);server.listen(port,host,done);});}catch(error){controller.abort();await agent.close();await runtime?.stop();throw error;}
  boundPort=server.address().port;
  origin=`http://${isLoopback?'127.0.0.1':(host==='0.0.0.0'||host==='::'?'127.0.0.1':host)}:${boundPort}`;
  lanUrls=computeLanMobileUrls(host,boundPort,isLoopback);
  void runtime?.start().catch(()=>{});
  return {origin,host,accessToken:effectiveToken,lanUrls,getMetrics,api,agent,runtime,async close(){controller.abort();server.closeAllConnections();await new Promise(done=>server.close(done));await agent.close();await runtime?.stop();}};
}
if(process.argv[1]&&fileURLToPath(import.meta.url)===resolve(process.argv[1])){
  const app=await startApp({port:Number(process.env.GEOSPACE_PORT||18780),host:process.env.GEOSPACE_HOST||'127.0.0.1',accessToken:process.env.GEOSPACE_ACCESS_TOKEN||null,home:process.env.GEOSPACE_HOME,runtimeRoot:process.env.GEOSPACE_RUNTIME_ROOT,backendUrl:process.env.GEOSPACE_BACKEND_URL,qgisExecutable:process.env.GEOSPACE_QGIS_EXECUTABLE,modelConfigPath:process.env.GEOSPACE_MODEL_CONFIG});
  console.log('GeoSpace '+app.origin);
  if(app.accessToken){console.log('Mobile / LAN URL: '+app.lanUrls[0]+'&token='+app.accessToken);}
  let closing=false;for(const sig of ['SIGTERM','SIGINT'])process.on(sig,async()=>{if(closing)return;closing=true;await app.close();process.exit(0);});
}
