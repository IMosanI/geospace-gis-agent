import {readFile,access} from 'node:fs/promises';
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
const configPath=process.env.GEOSPACE_MODEL_CONFIG||join(home,'model.json');
let modelConfig={};
try{modelConfig=JSON.parse(await readFile(configPath,'utf8'));}
catch(error){if(error.code!=='ENOENT')throw error;console.log('尚未配置主模型，手动 GIS 功能仍可使用。配置路径：'+configPath);}
const {startApp}=await import('../dist/server.mjs');
const app=await startApp({port:Number(process.env.GEOSPACE_PORT||18780),home,runtimeRoot:process.env.GEOSPACE_RUNTIME_ROOT||join(appRoot,'runtimes',process.platform+'-'+process.arch),backendUrl:process.env.GEOSPACE_BACKEND_URL,qgisExecutable:process.env.GEOSPACE_QGIS_EXECUTABLE,modelConfig});
console.log('GeoSpace '+app.origin);
let closing=false;for(const signal of ['SIGINT','SIGTERM'])process.on(signal,async()=>{if(closing)return;closing=true;await app.close();process.exit(0);});
