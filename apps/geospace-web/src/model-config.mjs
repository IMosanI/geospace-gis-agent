import {randomUUID} from 'node:crypto';
import {rename,unlink,writeFile} from 'node:fs/promises';
import {Context} from '@deepseek-ai/cordis';
import * as llm from '@deepseek-ai/dsh-llm';
import * as piAi from '@deepseek-ai/dsh-llm-pi-ai';
import {normalizeDirectApiKey} from './credential-store.mjs';

const routePattern=/^[a-z][a-z0-9-]{0,63}$/;
const envPattern=/^[A-Z_][A-Z0-9_]{1,127}$/;
export const protocols=[...piAi.supportedProtocols()];
const object=value=>value&&typeof value==='object'&&!Array.isArray(value);
const boundedInt=(value,max)=>Number.isSafeInteger(value)&&value>0&&value<=max;

function providerUrl(value){
  if(typeof value!=='string'||value.length>2048)return false;
  try{
    const url=new URL(value);
    return ['http:','https:'].includes(url.protocol)&&!url.username&&!url.password&&!url.search&&!url.hash;
  }catch{return false;}
}

const efforts=['low','medium','high'];
export function activeModel(config){
  return config.providers?.[config.provider]?.models?.find(m=>m.id===config.model);
}
export function modelOptions(config){
  const effort=activeModel(config)?.reasoningEffort;
  return {provider:config.provider||'',model:config.model||'',
    ...(config.maxTokens?{maxTokens:config.maxTokens}:{}),...(effort?{reasoningEffort:effort}:{})};
}
export function modelDisplay(config){
  const entry=activeModel(config);
  return {provider:config.provider,model:config.model,configured:!!config.model,
    modelEditable:!!entry,reasoningEffort:entry?.reasoningEffort??null,
    contextWindow:entry?.contextWindow??null,nativeWindow:entry?.nativeWindow??null,maxTokens:config.maxTokens??null};
}

export function patchModel(input,previous){
  if(!object(input)||input.provider!==previous.provider||input.model!==previous.model)
    throw new Error('当前模型已切换，请重新选择');
  const config=structuredClone(previous),entry=activeModel(config);
  if(!entry)throw new Error('请先在模型配置中添加自定义模型');
  if('reasoningEffort' in input){
    if(input.reasoningEffort===null)delete entry.reasoningEffort;
    else entry.reasoningEffort=input.reasoningEffort;
  }
  if('contextWindow' in input){
    if(input.contextWindow===null)delete entry.contextWindow;
    else entry.contextWindow=input.contextWindow;
  }
  validateEntry(entry,config.maxTokens);
  return {config,secretOps:{set:{},clear:[]}};
}
function validateEntry(entry,maxTokens){
  if(entry.reasoningEffort!==undefined&&(!efforts.includes(entry.reasoningEffort)||
    entry.reasoningEfforts===false||entry.reasoningEfforts&&!entry.reasoningEfforts[entry.reasoningEffort]))
    throw new Error('该模型不支持所选思考强度');
  if(entry.contextWindow!=null&&!boundedInt(entry.contextWindow,100_000_000))throw new Error('上下文窗口须为正整数');
  if(entry.contextWindow&&maxTokens>=entry.contextWindow)throw new Error('上下文窗口必须大于最大输出令牌数');
}

function publicProfile(profile){
  return {
    ...Object.fromEntries(['displayName','api'].filter(key=>typeof profile[key]==='string').map(key=>[key,profile[key]])),
    ...(providerUrl(profile.baseURL)?{baseURL:profile.baseURL}:{}),
    ...(envPattern.test(profile.apiKeyEnv||'')?{apiKeyEnv:profile.apiKeyEnv}:{}),
    ...(Array.isArray(profile.models)?{models:profile.models.map(model=>({
      id:model.id,...(model.nativeWindow?{nativeWindow:model.nativeWindow}:{}),...(model.reasoningEffort?{reasoningEffort:model.reasoningEffort}:{}),...(boundedInt(model.contextWindow,100_000_000)?{contextWindow:model.contextWindow}:{})
    }))}:{})
  };
}

/** Build provider map for pi-ai, omitting apiKeyEnv when a stored key takes precedence. */
export function runtimeProviders(providers={},credentialStore=null){
  return Object.fromEntries(Object.entries(providers||{}).map(([id,profile])=>{
    // The adapter accepts a capability map. Selected effort belongs to each request.
    if(profile.models)profile={...profile,models:profile.models.map(({reasoningEffort,nativeWindow,...model})=>{
      if(!model.contextWindow&&boundedInt(nativeWindow,100_000_000))model.contextWindow=nativeWindow;
      if(reasoningEffort&&model.reasoningEfforts===undefined)
        model.reasoningEfforts=Object.fromEntries(efforts.map(level=>[level,level]));
      return model;
    })};
    if(credentialStore?.has(id)&&profile?.apiKeyEnv){
      const {apiKeyEnv:_ignored,...rest}=profile;
      return [id,rest];
    }
    return [id,profile];
  }));
}

export function modelSettings(config,credentialStore=null){
  const providers=Object.fromEntries(Object.entries(config.providers||{}).map(([id,value])=>{
    const hasStored=Boolean(credentialStore?.has(id));
    const hasEnv=envPattern.test(value.apiKeyEnv||'')&&Boolean(process.env[value.apiKeyEnv]);
    const apiKeySource=hasStored?'stored':hasEnv?'env':'none';
    const apiKeyHint=hasStored?credentialStore.hint(id):'';
    return [id,{
      ...publicProfile(value),
      apiKeyPresent:hasStored||hasEnv,
      apiKeySource,
      ...(apiKeyHint?{apiKeyHint}:{}),
    }];
  }));
  return {provider:config.provider||'',model:config.model||'',maxTokens:config.maxTokens??null,providers,protocols};
}

/** Validate submitted config and separate write-only credential updates from model.json. */
export function parseModelConfigSubmission(input,previous={},credentialStore=null){
  if(!object(input)||!object(input.providers)||Object.keys(input.providers).length>32)throw new Error('供应商配置无效');
  const secretSet={},secretClear=new Set();
  const providers=Object.fromEntries(Object.entries(input.providers).map(([id,profile])=>{
    if(!routePattern.test(id)||id==='constructor'||!object(profile))throw new Error('供应商标识须使用小写字母、数字或连字符');
    if(profile.api&&(!protocols.includes(profile.api)))throw new Error('不支持该模型协议');
    if(profile.apiKeyEnv&&!envPattern.test(profile.apiKeyEnv))throw new Error('环境变量名须使用大写字母、数字或下划线');
    if(profile.baseURL&&!providerUrl(profile.baseURL))throw new Error('地址须为 HTTP(S) URL，且不含凭据、查询参数或片段');
    if(profile.displayName&&(typeof profile.displayName!=='string'||profile.displayName.length>120))throw new Error('供应商名称过长');
    if(profile.clearApiKey!==undefined&&typeof profile.clearApiKey!=='boolean')throw new Error('清除密钥参数无效');
    if(profile.apiKey!==undefined&&profile.apiKey!==null){
      const normalized=normalizeDirectApiKey(profile.apiKey);
      if(normalized)secretSet[id]=normalized;
      else if(profile.clearApiKey===true)secretClear.add(id);
    }else if(profile.clearApiKey===true){
      secretClear.add(id);
    }
    const old=Object.hasOwn(previous.providers||{},id)?previous.providers[id]:{};
    const clean={...old};
    delete clean.apiKey;
    delete clean.clearApiKey;
    for(const key of ['displayName','apiKeyEnv','baseURL','api']){
      delete clean[key];
      if(typeof profile[key]==='string'&&profile[key])clean[key]=profile[key];
    }
    if(profile.models!==undefined){
      if(!Array.isArray(profile.models)||profile.models.length<1||profile.models.length>100)throw new Error('每个自定义目录需要 1 至 100 个模型');
      const ids=new Set();
      clean.models=profile.models.map(model=>{
        if(!object(model)||typeof model.id!=='string'||!model.id.trim()||model.id.length>200||ids.has(model.id))throw new Error('模型 ID 不能为空、过长或重复');

        ids.add(model.id);
        const result={...old.models?.find(value=>value.id===model.id),id:model.id};
        if(old.baseURL!==clean.baseURL||old.api!==clean.api)delete result.nativeWindow;
        delete result.contextWindow;
        if(model.contextWindow!=null)result.contextWindow=model.contextWindow;
        delete result.reasoningEffort;
        if(model.reasoningEffort!=null)result.reasoningEffort=model.reasoningEffort;
        validateEntry(result,id===input.provider&&model.id===input.model?input.maxTokens:null);
        return result;
      });
    }else delete clean.models;
    return [id,clean];
  }));
  for(const id of credentialStore?.providerIds()||[]){
    if(!Object.hasOwn(providers,id))secretClear.add(id);
  }
  const {provider='',model='',maxTokens=null}=input;
  if(typeof provider!=='string'||typeof model!=='string'||model.length>200||Boolean(provider)!==Boolean(model))throw new Error('请选择供应商和默认模型');
  if(provider&&(!Object.hasOwn(providers,provider)||providers[provider].models&&!providers[provider].models.some(item=>item.id===model)))throw new Error('默认模型须属于所选供应商');
  if(maxTokens!=null&&!boundedInt(maxTokens,1_000_000))throw new Error('最大输出令牌数须为正整数');
  return {
    config:{...previous,provider,model,maxTokens,providers},
    secretOps:{set:secretSet,clear:[...secretClear]},
  };
}

export function validateModelConfig(input,previous={}){
  return parseModelConfigSubmission(input,previous).config;
}

export async function saveModelConfig(path,config){
  const temporary=path+'.'+randomUUID()+'.tmp';
  try{
    await writeFile(temporary,JSON.stringify(config,null,2)+'\n',{flag:'wx',mode:0o600});
    await rename(temporary,path);
  }finally{await unlink(temporary).catch(error=>{if(error.code!=='ENOENT')throw error;});}
}

export async function checkModelConfig(config,credentialStore=null){
  const ctx=new Context();
  try{
    if(credentialStore)ctx.provide('credentials',credentialStore.asService());
    await ctx.plugin(llm.default||llm).await();
    await ctx.plugin(piAi,{providers:runtimeProviders(config.providers,credentialStore)}).await();
    if(config.provider)await ctx.llm.prepareCall(modelOptions(config));
  }catch{throw new Error('无法加载模型配置，请检查供应商协议、地址和模型目录');}
  finally{await ctx.fiber.dispose();}
}

export async function probeModel(config,signal,credentialStore=null){
  const {provider,model}=config;
  if(!provider||!model)throw new Error('请先选择要测试的模型');
  const profile=config.providers[provider];
  const hasStored=Boolean(credentialStore?.has(provider));
  if(!hasStored&&profile.apiKeyEnv&&!process.env[profile.apiKeyEnv])throw new Error('尚未设置 '+profile.apiKeyEnv+' 环境变量');
  const ctx=new Context(),started=performance.now();
  signal=AbortSignal.any([signal,AbortSignal.timeout(10_000)]);
  try{
    if(credentialStore)ctx.provide('credentials',credentialStore.asService());
    await ctx.plugin(llm.default||llm).await();
    await ctx.plugin(piAi,{providers:runtimeProviders({[provider]:profile},credentialStore)}).await();
    let finished=false;
    for await(const chunk of ctx.llm.stream({...modelOptions(config),maxTokens:8,messages:[{role:'user',content:[{type:'text',text:'Reply OK.'}]}],signal})){
      if(chunk.type==='finish'){
        finished=['stop','max-tokens'].includes(chunk.reason?.kind);
        if(!finished&&chunk.reason?.kind==='error'){
          const code=chunk.reason?.failure?.code;
          if(['AUTHENTICATION','UNAUTHORIZED','MISSING_CREDENTIAL','INVALID_CREDENTIAL'].includes(code))throw new Error('模型鉴权失败');
        }
      }
    }
    if(!finished)throw new Error('模型未成功响应');
    return {ok:true,latencyMs:Math.round(performance.now()-started)};
  }catch(error){
    if(signal.aborted)throw new Error('模型连接测试超时或已取消');
    if(error.message==='模型鉴权失败'||['AUTHENTICATION','UNAUTHORIZED','MISSING_CREDENTIAL','INVALID_CREDENTIAL'].includes(error?.code)){
      throw new Error('模型鉴权失败');
    }
    // SDK and provider error messages may contain request or response data.
    throw new Error('模型连接失败，请检查供应商地址、模型 ID 和鉴权配置');
  }finally{await ctx.fiber.dispose();}
}

// Keep catalog capacity separate from a manual override so a restart can refresh it.
export async function resolveNativeWindow(config,credentialStore){
  const entry=activeModel(config),profile=config.providers?.[config.provider];
  if(!entry||entry.contextWindow||!profile.baseURL||!['openai-completions','openai-responses'].includes(profile.api))return;
  try{
    const capacity=await fetchProviderModels({api:profile.api,baseURL:profile.baseURL,
      providerId:config.provider,apiKeyEnv:profile.apiKeyEnv},AbortSignal.timeout(3500),credentialStore,entry.id);
    if(capacity)entry.nativeWindow=capacity;
  }catch{
    // A missing or offline catalog must not prevent opening an existing GIS project.
    // Use the last known capacity, or let the adapter resolve its own default.
  }
}

export async function fetchProviderModels(profile, signal, credentialStore = null, targetId = null) {
  if (!object(profile) || !['openai-completions', 'openai-responses'].includes(profile.api) || !providerUrl(profile.baseURL)) {
    throw new Error('请选择 OpenAI 兼容协议并填写有效的 API 地址');
  }
  const direct = profile.apiKey !== undefined && profile.apiKey !== null ? normalizeDirectApiKey(profile.apiKey) : '';
  const stored = !direct && !profile.clearApiKey && typeof profile.providerId === 'string' && routePattern.test(profile.providerId)
    ? (credentialStore?.get(profile.providerId) || '')
    : '';
  const keyName = profile.apiKeyEnv || '';
  if (typeof keyName !== 'string' || (keyName && !envPattern.test(keyName))) throw new Error('密钥环境变量名无效');
  const envKey = !direct && !stored && keyName ? (process.env[keyName] || '') : '';
  if (!direct && !stored && keyName && !envKey) throw new Error('尚未设置 ' + keyName + ' 环境变量');
  const key = direct || stored || envKey;

  const url = new URL(profile.baseURL);
  url.pathname = url.pathname.replace(/\/+$/, '') + '/models';
  let response, payload;
  try {
    response = await fetch(url, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]),
      redirect: 'error',
      headers: {Accept: 'application/json', ...(key ? {Authorization: 'Bearer ' + key} : {})},
    });
    if (response.ok && response.body) {
      const chunks = [];
      let size = 0;
      for await (const chunk of response.body) {
        size += chunk.length;
        if (size > 1024 * 1024) throw new Error('model catalog too large');
        chunks.push(chunk);
      }
      payload = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    } else {
      await response.body?.cancel();
    }
  } catch {
    throw new Error('无法读取模型列表，请检查 API 地址，或手动填写模型 ID');
  }
  if ([401, 403].includes(response.status)) throw new Error('读取模型列表时鉴权失败');
  if (!response.ok || !Array.isArray(payload?.data)) throw new Error('此服务未返回兼容模型列表，请手动填写模型 ID');
  if(targetId!==null){
    const m=payload.data.find(item=>item?.id===targetId);
    return [m?.context_window,m?.contextWindow,m?.context_length,m?.limit?.context,m?.max_input_tokens]
      .find(n=>boundedInt(n,100_000_000));
  }
  const ids = new Set();
  for (const item of payload.data) {
    if (typeof item?.id === 'string' && item.id.trim() && item.id.length <= 200) ids.add(item.id);
    if (ids.size === 500) break;
  }
  return {models: [...ids].sort((a, b) => a.localeCompare(b))};
}
