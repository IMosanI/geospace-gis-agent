import {createCipheriv,createDecipheriv,randomBytes,randomUUID} from 'node:crypto';
import {chmod,readFile,rename,unlink,writeFile} from 'node:fs/promises';
import {join} from 'node:path';

const VAULT_FILE='credentials.enc.json';
const KEY_FILE='.credentials.key';
const VAULT_AAD=Buffer.from('geospace:credentials:v1','utf8');
const RECORD_PREFIX='llm-pi-ai/';
const ENV_PATTERN=/^[A-Z_][A-Z0-9_]{1,127}$/;
const API_KEY_PATTERN=/^[\x21-\x7E]+$/;
const MAX_API_KEY_LENGTH=4096;

/** Normalize a directly submitted API key without logging or exposing secrets. */
export function normalizeDirectApiKey(raw){
  if(typeof raw!=='string')throw new Error('API 密钥必须是字符串');
  const trimmed=raw.trim();
  if(!trimmed)return '';
  if(trimmed.length>MAX_API_KEY_LENGTH||!API_KEY_PATTERN.test(trimmed)){
    throw new Error('API 密钥格式无效（仅支持可见 ASCII 字符，且不含空格或换行）');
  }
  return trimmed;
}

/** Mask an API key for non-sensitive UI status display only. */
export function maskApiKey(key){
  if(typeof key!=='string'||!key)return '';
  return key.length>=12?`${key.slice(0,3)}••••${key.slice(-4)}`:'••••';
}

function nextSecretMap(current,{set={},clear=[]}={}){
  const next=new Map(current);
  for(const id of clear)if(typeof id==='string')next.delete(id);
  for(const [id,value] of Object.entries(set)){
    if(typeof id==='string'&&typeof value==='string'&&value)next.set(id,value);
  }
  return next;
}

function sameSecretMap(left,right){
  if(left.size!==right.size)return false;
  for(const [key,value] of left)if(right.get(key)!==value)return false;
  return true;
}

function buildView(getMap){
  return {
    get(providerId){return typeof providerId==='string'?getMap().get(providerId):undefined;},
    has(providerId){return typeof providerId==='string'&&getMap().has(providerId);},
    hint(providerId){return maskApiKey(typeof providerId==='string'?getMap().get(providerId)||'':'');},
    providerIds(){return [...getMap().keys()];},
    asService(){
      return {
        async resolve(ref){
          const value=typeof ref==='string'&&ENV_PATTERN.test(ref)?process.env[ref]:undefined;
          return value?{value,source:'env'}:undefined;
        },
        async describe(ref){
          const value=typeof ref==='string'&&ENV_PATTERN.test(ref)?process.env[ref]:undefined;
          return {configured:Boolean(value),...(value?{source:'env'}:{}),writable:false};
        },
        async readRecord(key){
          if(typeof key!=='string'||!key.startsWith(RECORD_PREFIX))return undefined;
          const secret=getMap().get(key.slice(RECORD_PREFIX.length));
          return secret?{kind:'api-key',key:secret}:undefined;
        },
        async describeRecord(key){
          const id=typeof key==='string'&&key.startsWith(RECORD_PREFIX)?key.slice(RECORD_PREFIX.length):'';
          const secret=id?getMap().get(id):undefined;
          return {configured:Boolean(secret),...(secret?{kind:'api-key'}:{}),writable:false};
        },
        async listRecords(){
          return [...getMap().keys()].map(id=>({key:RECORD_PREFIX+id,kind:'api-key'}));
        },
        async set(){throw new Error('请通过模型配置页更新密钥');},
        async unset(){throw new Error('请通过模型配置页更新密钥');},
        async modifyRecord(){throw new Error('请通过模型配置页更新密钥');},
        async deleteRecord(){throw new Error('请通过模型配置页更新密钥');},
      };
    },
  };
}

/** Create an encrypted server-side credential store rooted under `home`. */
export async function createCredentialStore(home){
  const keyPath=join(home,KEY_FILE);
  const vaultPath=join(home,VAULT_FILE);
  let secrets=new Map();

  async function readMasterKey(){
    const raw=await readFile(keyPath,'utf8');
    const key=Buffer.from(raw.trim(),'base64');
    if(key.length!==32)throw new Error('invalid key length');
    return key;
  }

  async function ensureMasterKey(){
    try{
      const key=await readMasterKey();
      await chmod(keyPath,0o600).catch(()=>{});
      return key;
    }catch(error){
      if(error.code!=='ENOENT')throw new Error('无法解密本机密钥库，请检查或重置 credentials.enc.json 与 .credentials.key');
    }
    const key=randomBytes(32);
    try{
      await writeFile(keyPath,key.toString('base64')+'\n',{flag:'wx',mode:0o600});
      await chmod(keyPath,0o600).catch(()=>{});
      return key;
    }catch(error){
      if(error.code==='EEXIST')return readMasterKey();
      throw error;
    }
  }

  async function loadVault(){
    let rawVault;
    try{rawVault=await readFile(vaultPath,'utf8');}
    catch(error){if(error.code==='ENOENT')return;throw error;}
    try{
      const envelope=JSON.parse(rawVault);
      if(!envelope||typeof envelope!=='object'||Array.isArray(envelope)||envelope.version!==1||envelope.alg!=='aes-256-gcm'){
        throw new Error('invalid vault envelope');
      }
      if(typeof envelope.iv!=='string'||typeof envelope.tag!=='string'||typeof envelope.data!=='string'){
        throw new Error('invalid vault fields');
      }
      const masterKey=await readMasterKey();
      const iv=Buffer.from(envelope.iv,'base64');
      const tag=Buffer.from(envelope.tag,'base64');
      const data=Buffer.from(envelope.data,'base64');
      if(iv.length!==12||tag.length!==16)throw new Error('invalid cipher parameters');
      const decipher=createDecipheriv('aes-256-gcm',masterKey,iv);
      decipher.setAAD(VAULT_AAD);
      decipher.setAuthTag(tag);
      const plaintext=Buffer.concat([decipher.update(data),decipher.final()]).toString('utf8');
      const payload=JSON.parse(plaintext);
      const providers=payload?.providers;
      if(!providers||typeof providers!=='object'||Array.isArray(providers))throw new Error('invalid vault payload');
      const loaded=new Map();
      for(const [id,value] of Object.entries(providers)){
        if(typeof value==='string'&&value)loaded.set(id,normalizeDirectApiKey(value));
      }
      secrets=loaded;
    }catch{
      throw new Error('无法解密本机密钥库，请检查或重置 credentials.enc.json 与 .credentials.key');
    }
  }

  async function persist(map){
    if(map.size===0){
      await unlink(vaultPath).catch(error=>{if(error.code!=='ENOENT')throw error;});
      return;
    }
    const masterKey=await ensureMasterKey();
    const iv=randomBytes(12);
    const cipher=createCipheriv('aes-256-gcm',masterKey,iv);
    cipher.setAAD(VAULT_AAD);
    const plaintext=Buffer.from(JSON.stringify({providers:Object.fromEntries(map)}),'utf8');
    const encrypted=Buffer.concat([cipher.update(plaintext),cipher.final()]);
    const tag=cipher.getAuthTag();
    const envelope={version:1,alg:'aes-256-gcm',iv:iv.toString('base64'),tag:tag.toString('base64'),data:encrypted.toString('base64')};
    const temporary=vaultPath+'.'+randomUUID()+'.tmp';
    try{
      await writeFile(temporary,JSON.stringify(envelope,null,2)+'\n',{flag:'wx',mode:0o600});
      await chmod(temporary,0o600).catch(()=>{});
      await rename(temporary,vaultPath);
    }finally{
      await unlink(temporary).catch(error=>{if(error.code!=='ENOENT')throw error;});
    }
  }

  await loadVault();

  return {
    ...buildView(()=>secrets),
    snapshot(){return new Map(secrets);},
    withOverlay(ops){
      const overlay=nextSecretMap(secrets,ops);
      return buildView(()=>overlay);
    },
    async apply(ops){
      const next=nextSecretMap(secrets,ops);
      if(sameSecretMap(next,secrets))return false;
      await persist(next);
      secrets=next;
      return true;
    },
    async restore(previousMap){
      const restored=new Map(previousMap);
      await persist(restored);
      secrets=restored;
    },
  };
}
