import {access} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {join,resolve} from 'node:path';
import {homedir} from 'node:os';
import {spawnSync} from 'node:child_process';
const appRoot=fileURLToPath(new URL('../',import.meta.url));
if(Number(process.versions.node.split('.')[0])<24)throw new Error('请安装 Node.js 24 或更新版本。');
try{await access(join(appRoot,'node_modules/@deepseek-ai/dsh-agent/package.json'));}
catch{
 console.log('首次启动：安装已锁定的 Agent 框架依赖…');
 const result=spawnSync(process.platform==='win32'?'npm.cmd':'npm',['ci','--omit=dev'],{cwd:appRoot,stdio:'inherit',shell:process.platform==='win32',windowsHide:true});
 if(result.status!==0)throw new Error('依赖安装失败，请检查网络后重新启动。');
}
const home=resolve(process.env.GEOSPACE_HOME||join(homedir(),'.geospace','standalone'));
const {startApp}=await import('../dist/server.mjs');
const app=await startApp({port:Number(process.env.GEOSPACE_PORT||18780),host:process.env.GEOSPACE_HOST||'127.0.0.1',accessToken:process.env.GEOSPACE_ACCESS_TOKEN||null,home,runtimeRoot:process.env.GEOSPACE_RUNTIME_ROOT,backendUrl:process.env.GEOSPACE_BACKEND_URL,qgisExecutable:process.env.GEOSPACE_QGIS_EXECUTABLE,modelConfigPath:process.env.GEOSPACE_MODEL_CONFIG});
console.log('GeoSpace '+app.origin);
if(app.accessToken){console.log('Mobile / LAN URL: '+app.lanUrls[0]+'&token='+app.accessToken);}
let closing=false;for(const signal of ['SIGINT','SIGTERM'])process.on(signal,async()=>{if(closing)return;closing=true;await app.close();process.exit(0);});
