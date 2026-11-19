import React,{useEffect,useState} from 'react';

type Model={id:string;contextWindow?:number};
type Provider={displayName?:string;api?:string;baseURL?:string;apiKeyEnv?:string;apiKeyPresent?:boolean;models?:Model[]};
type Settings={provider:string;model:string;maxTokens:number|null;providers:Record<string,Provider>;protocols:string[];pending?:boolean};
const endpoint='/api/app/model-config';
const apiProfiles=[
  {id:'custom',label:'自定义 OpenAI 兼容 API',baseURL:'',apiKeyEnv:'',models:[{id:''}]},
  {id:'openai',label:'OpenAI',baseURL:'https://api.openai.com/v1',apiKeyEnv:'OPENAI_API_KEY',models:[{id:''}]},
  {id:'deepseek',label:'DeepSeek',baseURL:'https://api.deepseek.com/v1',apiKeyEnv:'DEEPSEEK_API_KEY',models:[{id:''}]},
  {id:'openrouter',label:'OpenRouter',baseURL:'https://openrouter.ai/api/v1',apiKeyEnv:'OPENROUTER_API_KEY',models:[{id:''}]},
];

export function ModelConfigWorkspace(){
  const [settings,setSettings]=useState<Settings|null>(null);
  const [selected,setSelected]=useState(''),[newId,setNewId]=useState('');
  const [preset,setPreset]=useState('custom'),[discovered,setDiscovered]=useState<string[]|null>(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  async function request(action:'load'|'save'|'test',signal?:AbortSignal){
    setBusy(true);setError('');setNotice('');
    try{
      const response=await fetch(endpoint+(action==='test'?'/test':''),{
        method:action==='load'?'GET':action==='save'?'PUT':'POST',
        ...(action!=='load'?{headers:{'Content-Type':'application/json'},body:JSON.stringify(settings)}:{}),signal
      });
      const value=await response.json();
      if(!response.ok)throw new Error(value.error);
      if(action==='test')setNotice(`连接成功 · ${value.latencyMs} ms`);
      else{
        setSettings(value);
        setSelected(current=>Object.hasOwn(value.providers,current)?current:Object.keys(value.providers)[0]||'');
        if(action==='save')setNotice(value.pending?'已保存。当前对话完成后生效。':'已保存并应用');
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
  function editProvider(patch:Partial<Provider>){
    if(!settings||!profile)return;
    const next={...profile,...patch};
    if('apiKeyEnv'in patch)next.apiKeyPresent=undefined;
    if('apiKeyEnv'in patch||'baseURL'in patch||'api'in patch)setDiscovered(null);
    setSettings({...settings,providers:{...settings.providers,[selected]:next}});
  }
  function editModels(models:Model[]){
    const next={...settings!,providers:{...settings!.providers,[selected]:{...profile,models}}};
    if(next.provider===selected&&!models.some(model=>model.id===next.model))next.model=models[0]?.id||'';
    setSettings(next);
  }
  const template=apiProfiles.find(item=>item.id===preset) || apiProfiles[0];
  const providerId=newId.trim() || (template.id==='custom' ? '' : template.id);
  const canAdd=/^[a-z][a-z0-9-]{0,63}$/.test(providerId)&&providerId!=='constructor'&&!Object.hasOwn(settings.providers,providerId);
  const canDiscover=Boolean(profile?.baseURL&&['openai-completions','openai-responses'].includes(profile.api||''));
  function addProvider(){
    if(!settings||!canAdd)return;
    setSettings({...settings,providers:{...settings.providers,[providerId]:{
      displayName:template.id==='custom'?providerId:template.label,
      api:'openai-completions',baseURL:template.baseURL,apiKeyEnv:template.apiKeyEnv,models:template.models,
    }}});
    setSelected(providerId);setNewId('');setDiscovered(null);
  }
  async function discover(){
    if(!canDiscover||!profile)return;
    setBusy(true);setError('');setNotice('');setDiscovered(null);
    try{
      const response=await fetch(endpoint+'/models',{
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({api:profile.api,baseURL:profile.baseURL,apiKeyEnv:profile.apiKeyEnv}),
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
    setSettings({...settings,providers,...(settings.provider===selected?{provider:'',model:''}:{})});
    setSelected(Object.keys(providers)[0]||'');setDiscovered(null);
  }
  return <section className="app-model-config" aria-label="模型供应商与路由">
    <fieldset disabled={busy}>
      <legend>API 供应商</legend>
      <div className="app-config-actions">
        <label>当前编辑<select value={selected} onChange={event=>{setSelected(event.target.value);setDiscovered(null);}}><option value="">选择供应商</option>{Object.keys(settings.providers).map(id=><option key={id} value={id}>{settings.providers[id].displayName||id}</option>)}</select></label>
        <label>API 模板<select value={preset} onChange={event=>setPreset(event.target.value)}>{apiProfiles.map(item=><option value={item.id} key={item.id}>{item.label}</option>)}</select></label>
        <label>新供应商标识<input value={newId} placeholder={template.id==='custom'?'my-gateway':template.id} onChange={event=>setNewId(event.target.value)}/></label>
        <button onClick={addProvider} disabled={!canAdd}>添加供应商</button>
        {profile&&<button onClick={removeProvider}>移除供应商</button>}
      </div>
      {profile&&<>
        <div className="app-config-fields">
          <label>显示名称<input value={profile.displayName||''} onChange={event=>editProvider({displayName:event.target.value})}/></label>
          <label>协议<select value={profile.api||''} onChange={event=>editProvider({api:event.target.value})}><option value="">供应商默认</option>{settings.protocols.map(api=><option key={api}>{api}</option>)}</select></label>
          <label>API 基础地址<input type="url" value={profile.baseURL||''} placeholder="https://provider.example/v1" onChange={event=>editProvider({baseURL:event.target.value})}/></label>
          <label>密钥环境变量名<input value={profile.apiKeyEnv||''} placeholder="GEOSPACE_MODEL_API_KEY" onChange={event=>editProvider({apiKeyEnv:event.target.value})}/></label>
        </div>
        <p className="gs-muted">{profile.apiKeyPresent===true?'已检测到环境变量':profile.apiKeyPresent===false?'未检测到指定环境变量':'保存后检查启动环境'}。在启动 GeoSpace 的终端设置变量。</p>
        <h3>模型目录</h3>
        <div className="app-config-actions">
          <button disabled={!canDiscover} onClick={()=>void discover()}>从 API 读取模型</button>
          {discovered!==null&&(discovered.length
            ?<label>添加 API 模型<select value="" onChange={event=>pickModel(event.target.value)}>
              <option value="">选择模型…</option>{discovered.filter(id=>!profile.models?.some(model=>model.id===id)).map(id=><option key={id}>{id}</option>)}
            </select></label>
            :<span className="gs-muted">API 未返回可用模型，可手动填写模型 ID。</span>)}
        </div>
        {profile.models?.map((model,index)=><div className="app-config-actions" key={index}>
          <label>模型 ID<input value={model.id} onChange={event=>editModels(profile.models!.map((item,i)=>i===index?{...item,id:event.target.value}:item))}/></label>
          <label>上下文窗口<input type="number" min={1} placeholder="默认" value={model.contextWindow??''} onChange={event=>editModels(profile.models!.map((item,i)=>i===index?{...item,contextWindow:event.target.value?Number(event.target.value):undefined}:item))}/></label>
          <button onClick={()=>profile.models!.length===1?editProvider({models:undefined}):editModels(profile.models!.filter((_,i)=>i!==index))}>移除模型</button>
        </div>)}
        {!profile.models&&<p className="gs-muted">使用供应商目录。添加模型后将改用自定义目录。</p>}
        <button onClick={()=>editModels([...(profile.models||[]),{id:''}])}>添加模型</button>
      </>}
    </fieldset>
    <fieldset disabled={busy}>
      <legend>默认路由</legend>
      <div className="app-config-fields">
        <label>默认供应商<select value={settings.provider} onChange={event=>{const provider=event.target.value;setSettings({...settings,provider,model:settings.providers[provider]?.models?.[0]?.id||''});}}><option value="">暂不配置</option>{Object.keys(settings.providers).map(id=><option key={id} value={id}>{settings.providers[id].displayName||id}</option>)}</select></label>
        <label>默认模型{route?.models
          ?<select value={settings.model} onChange={event=>setSettings({...settings,model:event.target.value})}>{route.models.map((model,index)=><option key={index} value={model.id}>{model.id||'未命名模型'}</option>)}</select>
          :<input disabled={!route} value={settings.model} onChange={event=>setSettings({...settings,model:event.target.value})}/>}</label>
        <label>最大输出令牌数<input type="number" min={1} value={settings.maxTokens??''} placeholder="模型默认" onChange={event=>setSettings({...settings,maxTokens:event.target.value?Number(event.target.value):null})}/></label>
      </div>
    </fieldset>
    <div className="app-config-actions">
      <button className="gs-primary" disabled={busy} onClick={()=>void request('save')}>保存并应用</button>
      <button disabled={busy||!settings.provider||!settings.model} title="向指定供应商发送一次最小模型请求" onClick={()=>void request('test')}>测试模型连通性</button>
      {busy&&<span role="status">处理中…</span>}{notice&&<span role="status">{notice}</span>}
      {error&&<span className="gs-error" role="alert">{error}</span>}
    </div>
  </section>;
}
