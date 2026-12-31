import {EffortSelect,UsageSummary,type ModelUsage} from './ModelControls';
import React,{useEffect,useState} from 'react';

type Model={id:string;contextWindow?:number;nativeWindow?:number;reasoningEffort?:string};
type KeySource='stored'|'env'|'none';
type Provider={displayName?:string;api?:string;baseURL?:string;apiKeyEnv?:string;apiKeyPresent?:boolean;apiKeySource?:KeySource;apiKeyHint?:string;models?:Model[]};
type Settings={provider:string;model:string;maxTokens:number|null;providers:Record<string,Provider>;protocols:string[];pending?:boolean};
const endpoint='/api/app/model-config';
const apiProfiles=[
  {id:'custom',label:'自定义 OpenAI 兼容 API',baseURL:'',suggestedEnv:'GEOSPACE_MODEL_API_KEY',models:[{id:''}]},
  {id:'magpie',label:'Magpie · DeepSeek V4.1 Flash',baseURL:'http://127.0.0.1:3425/v1',suggestedEnv:'GEOSPACE_MAGPIE_TOKEN',models:[{id:'workbuddy-ai/deepseek-v4.1-flash'}]},
  {id:'openai',label:'OpenAI',baseURL:'https://api.openai.com/v1',suggestedEnv:'OPENAI_API_KEY',models:[{id:''}]},
  {id:'deepseek',label:'DeepSeek',baseURL:'https://api.deepseek.com/v1',suggestedEnv:'DEEPSEEK_API_KEY',models:[{id:''}]},
  {id:'openrouter',label:'OpenRouter',baseURL:'https://openrouter.ai/api/v1',suggestedEnv:'OPENROUTER_API_KEY',models:[{id:''}]},
];

export function ModelConfigWorkspace({usage}:{usage?:ModelUsage}){
  const [settings,setSettings]=useState<Settings|null>(null);
  const [selected,setSelected]=useState(''),[newId,setNewId]=useState('');
  const [preset,setPreset]=useState('custom'),[discovered,setDiscovered]=useState<string[]|null>(null);
  const [keyDrafts,setKeyDrafts]=useState<Record<string,string>>({});
  const [clearKeys,setClearKeys]=useState<Record<string,boolean>>({});
  const [showDraftKey,setShowDraftKey]=useState(false);
  const [showAdvanced,setShowAdvanced]=useState(false);
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');

  function buildPayload(){
    if(!settings)return null;
    const providers=Object.fromEntries(Object.entries(settings.providers).map(([id,item])=>{
      const {apiKeyPresent:_present,apiKeySource:_source,apiKeyHint:_hint,...rest}=item;
      const draft=(keyDrafts[id]||'').trim();
      const cleared=Boolean(clearKeys[id]);
      return [id,{
        ...rest,
        ...(draft?{apiKey:draft}:cleared?{clearApiKey:true}:{}),
      }];
    }));
    return {...settings,providers};
  }

  async function request(action:'load'|'save'|'test',signal?:AbortSignal){
    setBusy(true);setError('');setNotice('');
    try{
      const payload=action==='load'?undefined:buildPayload();
      const response=await fetch(endpoint+(action==='test'?'/test':''),{
        method:action==='load'?'GET':action==='save'?'PUT':'POST',
        ...(action!=='load'?{headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{}),signal
      });
      const value=await response.json();
      if(!response.ok)throw new Error(value.error);
      if(action==='test')setNotice(`连接成功 · ${value.latencyMs} ms`);
      else{
        const nextSelected=Object.hasOwn(value.providers,selected)?selected:value.provider||Object.keys(value.providers)[0]||'';
        setSettings(value);
        setSelected(nextSelected);
        setShowAdvanced(Boolean(value.providers[nextSelected]?.apiKeyEnv));
        if(action==='save'){
          setKeyDrafts({});
          setClearKeys({});
          setShowDraftKey(false);
          setNotice(value.pending?'已保存。当前对话完成后生效。':'已保存并应用');
        }
      }
    }catch(reason:any){if(!signal?.aborted)setError(reason.message);}
    finally{if(!signal?.aborted)setBusy(false);}
  }
  useEffect(()=>{
    const controller=new AbortController();
    void request('load',controller.signal);
    return()=>controller.abort();
  },[]);
  if(!settings)return <section><p role={error?'alert':'status'}>{error||'正在读取模型配置…'}</p>{error&&<button onClick={()=>void request('load')}>重新读取</button>}</section>;
  const profile=Object.hasOwn(settings.providers,selected)?settings.providers[selected]:null;
  const route=Object.hasOwn(settings.providers,settings.provider)?settings.providers[settings.provider]:null;
  function selectProvider(id:string){
    setSelected(id);
    setDiscovered(null);
    setShowDraftKey(false);
    setShowAdvanced(Boolean(settings?.providers[id]?.apiKeyEnv));
  }
  function editProvider(patch:Partial<Provider>){
    if(!settings||!profile)return;
    const next={...profile,...patch};
    if('apiKeyEnv'in patch&&profile.apiKeySource!=='stored'){
      next.apiKeyPresent=undefined;
      next.apiKeySource=undefined;
    }
    if('apiKeyEnv'in patch||'baseURL'in patch||'api'in patch)setDiscovered(null);
    setSettings({...settings,providers:{...settings.providers,[selected]:next}});
  }
  function editModels(models:Model[]){
    const next={...settings!,providers:{...settings!.providers,[selected]:{...profile,models}}};
    if(next.provider===selected&&!models.some(model=>model.id===next.model))next.model=models[0]?.id||'';
    setSettings(next);
  }
  function updateModel(index:number,patch:Partial<Model>){
    if(profile?.models)editModels(profile.models.map((item,i)=>i===index?{...item,...patch}:item));
  }
  const template=apiProfiles.find(item=>item.id===preset) || apiProfiles[0];
  const providerId=newId.trim() || (template.id==='custom' ? '' : template.id);
  const canAdd=/^[a-z][a-z0-9-]{0,63}$/.test(providerId)&&providerId!=='constructor'&&!Object.hasOwn(settings.providers,providerId);
  const canDiscover=Boolean(profile?.baseURL&&['openai-completions','openai-responses'].includes(profile.api||''));
  function addProvider(){
    if(!settings||!canAdd)return;
    setSettings({...settings,providers:{...settings.providers,[providerId]:{
      displayName:template.id==='custom'?providerId:template.label,
      api:'openai-completions',baseURL:template.baseURL,apiKeyEnv:'',models:template.models,
    }}});
    if(template.id==='magpie')setKeyDrafts(prev=>({...prev,[providerId]:'magpie'}));
    setSelected(providerId);setNewId('');setDiscovered(null);setShowDraftKey(false);setShowAdvanced(false);
  }
  async function discover(){
    if(!canDiscover||!profile)return;
    setBusy(true);setError('');setNotice('');setDiscovered(null);
    try{
      const draft=(keyDrafts[selected]||'').trim();
      const cleared=Boolean(clearKeys[selected]);
      const response=await fetch(endpoint+'/models',{
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({
          providerId:selected,
          api:profile.api,
          baseURL:profile.baseURL,
          apiKeyEnv:profile.apiKeyEnv,
          ...(draft?{apiKey:draft}:{}),
          ...(cleared?{clearApiKey:true}:{}),
        }),
      });
      const value=await response.json();
      if(!response.ok)throw new Error(value.error);
      setDiscovered(value.models);
    }catch(reason:any){setError(reason.message);}
    finally{setBusy(false);}
  }
  function pickModel(id:string){
    if(!id||!profile)return;
    const models=profile.models||[];
    if(models.some(model=>model.id===id))return;
    const blank=models.findIndex(model=>!model.id);
    editModels(blank<0 ? [...models,{id}] : models.map((model,index)=>index===blank?{...model,id}:model));
  }
  function removeProvider(){
    if(!settings)return;
    const providers={...settings.providers};
    delete providers[selected];
    setKeyDrafts(prev=>{const next={...prev};delete next[selected];return next;});
    setClearKeys(prev=>{const next={...prev};delete next[selected];return next;});
    const nextId=Object.keys(providers)[0]||'';
    setSettings({...settings,providers,...(settings.provider===selected?{provider:'',model:''}:{})});
    setSelected(nextId);setDiscovered(null);setShowDraftKey(false);setShowAdvanced(Boolean(providers[nextId]?.apiKeyEnv));
  }

  const draftKey=profile?(keyDrafts[selected]||''):'';
  const draftTrimmed=draftKey.trim();
  const willClear=profile?Boolean(clearKeys[selected]):false;
  const keySource:KeySource=profile?.apiKeySource||(profile?.apiKeyPresent?'env':'none');
  const suggestedEnv=apiProfiles.find(item=>item.id===selected)?.suggestedEnv||'GEOSPACE_MODEL_API_KEY';

  let secretTone:'is-ok'|'is-warn'|''='';
  let secretStatus='';
  if(profile){
    if(draftTrimmed){
      secretTone='is-ok';
      secretStatus='已输入新密钥，点击「测试模型连通性」或「保存并应用」后生效（仅加密保存于本机服务端）。';
    }else if(willClear){
      secretTone='is-warn';
      secretStatus=`将在保存后清除已存密钥${profile.apiKeyEnv?`；之后将尝试读取环境变量 ${profile.apiKeyEnv}`:''}。`;
    }else if(keySource==='stored'){
      secretTone='is-ok';
      secretStatus=`已安全加密保存于本机服务端（${profile.apiKeyHint||'仅服务端可见'}），不写入配置文件也不回传浏览器。留空可保持当前密钥不变。`;
    }else if(keySource==='env'){
      secretTone='is-ok';
      secretStatus=`当前正在通过环境变量 ${profile.apiKeyEnv} 读取密钥；如上方直接填入密钥并保存，将优先使用加密存储密钥。`;
    }else if(profile.apiKeyEnv){
      secretTone='is-warn';
      secretStatus=`未检测到环境变量 ${profile.apiKeyEnv}。可直接在此输入 API 密钥，或在启动 GeoSpace 的终端设置该变量。`;
    }else{
      secretStatus='尚未填写 API 密钥。支持直接加密保存；若连接无需鉴权的本地服务（如部分 Ollama/vLLM 实例）可留空。';
    }
  }

  return <section className="app-model-config" aria-label="模型供应商与路由">
    <header className="app-model-config-head">
      <h2>模型供应商与默认路由</h2>
      <p className="gs-muted">管理独立 Web 中 GIS 助手使用的大模型 API 供应商与默认模型。API 密钥经服务端 AES-256-GCM 加密后仅保存在本机，不写入模型配置、不注入子进程环境且不回传浏览器。</p>
    </header>
    <fieldset className="app-config-card" disabled={busy}>
      <legend>API 供应商</legend>
      <div className="app-config-row">
        <label>当前编辑<select value={selected} onChange={event=>selectProvider(event.target.value)}><option value="">选择供应商</option>{Object.keys(settings.providers).map(id=><option key={id} value={id}>{settings.providers[id].displayName||id}</option>)}</select></label>
        {profile&&<button type="button" className="app-config-danger" onClick={removeProvider}>移除供应商</button>}
      </div>
      <div className="app-config-add-row">
        <label>API 模板<select value={preset} onChange={event=>setPreset(event.target.value)}>{apiProfiles.map(item=><option value={item.id} key={item.id}>{item.label}</option>)}</select></label>
        <label>新供应商标识<input value={newId} placeholder={template.id==='custom'?'my-gateway':template.id} onChange={event=>setNewId(event.target.value)}/></label>
        <button type="button" onClick={addProvider} disabled={!canAdd}>添加供应商</button>
      </div>
      {profile&&<>
        <h3>模型与上下文</h3>
        <p className="gs-muted">思考强度和上下文窗口按模型保存，所有工程共用。窗口留空时自动使用模型原生容量。</p>
        <div className="app-config-actions">
          <button type="button" disabled={!canDiscover} onClick={()=>void discover()}>从 API 读取模型</button>
          {discovered!==null&&(discovered.length
            ?<label>添加 API 模型<select value="" onChange={event=>pickModel(event.target.value)}>
              <option value="">选择模型…</option>{discovered.filter(id=>!profile.models?.some(model=>model.id===id)).map(id=><option key={id}>{id}</option>)}
            </select></label>
            :<span className="gs-muted">API 未返回可用模型，可手动填写模型 ID。</span>)}
        </div>
        {profile.models?.map((model,index)=><div className="app-model-entry" key={index}>
          <datalist id={'context-sizes-'+index}>
            {[8192,16384,32768,65536,131072,262144,524288,1048576]
              .filter(n=>n>(settings.maxTokens||0)&&(!model.nativeWindow||n<model.nativeWindow))
              .map(n=><option key={n} value={n}>{n===1048576?'1M':n/1024+'K'}</option>)}
          </datalist>
          <div className="app-model-fields">
            <label>模型 ID<input value={model.id} onChange={event=>updateModel(index,{id:event.target.value})}/></label>
            <label>思考强度<EffortSelect value={model.reasoningEffort} onChange={v=>updateModel(index,{reasoningEffort:v||undefined})}/></label>
            <label>上下文窗口（token）
              <input type="number" list={'context-sizes-'+index} min={(settings.maxTokens||0)+1} value={model.contextWindow??''}
                placeholder={model.nativeWindow?'原生 · '+([1000000,1048576].includes(model.nativeWindow)?'1M':model.nativeWindow.toLocaleString('zh-CN')):'自动获取原生窗口'}
                onChange={event=>updateModel(index,{contextWindow:event.target.value?Number(event.target.value):undefined})}/>
            </label>
            {model.contextWindow!=null&&<button type="button" onClick={()=>updateModel(index,{contextWindow:undefined})}>恢复原生</button>}
            <button type="button" className="app-config-danger" onClick={()=>profile.models!.length===1?editProvider({models:undefined}):editModels(profile.models!.filter((_,i)=>i!==index))}>移除模型</button>
          </div>
          {usage&&usage.provider===selected&&usage.model===model.id&&<UsageSummary usage={usage}/>}
        </div>)}
        {!profile.models&&<p className="gs-muted">使用供应商目录。添加模型后将改用自定义目录。</p>}
        <button type="button" onClick={()=>editModels([...(profile.models||[]),{id:''}])}>添加模型</button>
        <h3>连接设置</h3>
        <div className="app-config-fields">
          <label>显示名称<input value={profile.displayName||''} onChange={event=>editProvider({displayName:event.target.value})}/></label>
          <label>协议<select value={profile.api||''} onChange={event=>editProvider({api:event.target.value})}><option value="">供应商默认</option>{settings.protocols.map(api=><option key={api}>{api}</option>)}</select></label>
          <label>API 基础地址<input type="url" value={profile.baseURL||''} placeholder="https://provider.example/v1" onChange={event=>editProvider({baseURL:event.target.value})}/></label>
        </div>
        <div className="app-config-secret">
          <label>API 密钥
            <div className="app-secret-input-row">
              <input
                type={showDraftKey?'text':'password'}
                value={draftKey}
                autoComplete="new-password"
                spellCheck={false}
                placeholder={keySource==='stored'&&!willClear?`已加密保存（${profile.apiKeyHint||'仅服务端'}），留空则保持不变`:'直接粘贴 API 密钥（如 sk-...）'}
                onChange={event=>{
                  const val=event.target.value;
                  setKeyDrafts(prev=>({...prev,[selected]:val}));
                  if(val.trim())setClearKeys(prev=>({...prev,[selected]:false}));
                  setDiscovered(null);
                }}
              />
              <button type="button" disabled={!draftKey} onClick={()=>setShowDraftKey(v=>!v)} title="仅可切换当前输入框内的未保存明文">{showDraftKey?'隐藏':'显示'}</button>
              {keySource==='stored'&&<button
                type="button"
                className={willClear?'':'app-config-danger'}
                onClick={()=>{
                  setClearKeys(prev=>({...prev,[selected]:!willClear}));
                  setKeyDrafts(prev=>({...prev,[selected]:''}));
                  setShowDraftKey(false);
                  setDiscovered(null);
                }}
              >{willClear?'撤销清除':'清除密钥'}</button>}
            </div>
          </label>
          <p className={`app-secret-status ${secretTone}`}>{secretStatus}</p>
        </div>
        <details
          className="app-config-advanced"
          open={showAdvanced}
          onToggle={event=>{
            const open=event.currentTarget.open;
            if(open!==showAdvanced)setShowAdvanced(open);
          }}
        >
          <summary>高级：改用服务端环境变量名（可选）</summary>
          <label>密钥环境变量名<input value={profile.apiKeyEnv||''} placeholder={suggestedEnv} onChange={event=>editProvider({apiKeyEnv:event.target.value})}/></label>
          <p className="gs-muted">仅在希望从终端环境变量读取而非在网页填写时使用；若上方已保存直接密钥，将优先使用加密存储的密钥。</p>
        </details>
      </>}
    </fieldset>
    <fieldset className="app-config-card" disabled={busy}>
      <legend>默认路由</legend>
      {usage&&!route?.models&&usage.provider===settings.provider&&usage.model===settings.model&&<UsageSummary usage={usage}/>}
      <div className="app-config-fields">
        <label>默认供应商<select value={settings.provider} onChange={event=>{const provider=event.target.value;setSettings({...settings,provider,model:settings.providers[provider]?.models?.[0]?.id||''});}}><option value="">暂不配置</option>{Object.keys(settings.providers).map(id=><option key={id} value={id}>{settings.providers[id].displayName||id}</option>)}</select></label>
        <label>默认模型{route?.models
          ?<select value={settings.model} onChange={event=>setSettings({...settings,model:event.target.value})}>{route.models.map((model,index)=><option key={index} value={model.id}>{model.id||'未命名模型'}</option>)}</select>
          :<input disabled={!route} placeholder={route?'输入模型 ID':'请先选择默认供应商'} value={settings.model} onChange={event=>setSettings({...settings,model:event.target.value})}/>}</label>
        <label>最大输出令牌数<input type="number" min={1} value={settings.maxTokens??''} placeholder="模型默认" onChange={event=>setSettings({...settings,maxTokens:event.target.value?Number(event.target.value):null})}/></label>
      </div>
    </fieldset>
    <div className="app-config-actions">
      <button type="button" className="gs-primary" disabled={busy} onClick={()=>void request('save')}>保存并应用</button>
      <button type="button" disabled={busy||!settings.provider||!settings.model} title="向指定供应商发送一次最小模型请求" onClick={()=>void request('test')}>测试模型连通性</button>
      {busy&&<span role="status">处理中…</span>}{notice&&<span role="status">{notice}</span>}
      {error&&<span className="gs-error" role="alert">{error}</span>}
    </div>
  </section>;
}
