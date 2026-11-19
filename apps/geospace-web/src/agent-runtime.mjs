import {createChatProjection} from './chat-projection.mjs';
import {defineTool} from '@deepseek-ai/dsh-tools';
import pkg from '../package.json' with {type:'json'};
import {Context} from '@deepseek-ai/cordis';
import {createUserMessage} from '@deepseek-ai/dsh-llm';
import {mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {registerAssistant} from '@geospace/gis-core/agent';

export function visibleEvents(events){const projection=createChatProjection({});projection.seed(events);return projection.snapshot().messages;}

export async function createAgentRuntime({api,routes,home,modelConfig}){
  const root=new Context(),records=new Map(),sessions=new Map(),opening=new Map(),listeners=new Map();
  const notify=id=>{for(const fn of listeners.get(id)||[])fn();};
  const workspaceRoot=join(home,'workspaces');
  root.provide('connection',{fetch:{register(route){routes.set(route.path,route);}}});
  root.provide('sessionController',{async resolveAgent(id){const rec=[...records.values()].find(r=>r.agent.id===id);return rec?{agent:rec.agent}:{error:{message:'会话未载入'}};}});
  async function mount(name,config){const module=await import('@deepseek-ai/'+name);const fork=root.plugin(module.default||module,config);await fork.await();return fork;}
  await mount('cordis-plugin-timer');
  for(const name of ['dsh-llm','dsh-session','dsh-system-prompt','dsh-tools','dsh-session-projection','dsh-agent','dsh-jobs-local','dsh-token-meter','dsh-llm-retry'])await mount(name,name==='dsh-system-prompt'?{includeHarnessIdentity:false,includeRuntimeContext:true,personaPrefix:'你是 GeoSpace GIS 助手。使用已登记的工程数据和 GIS 工具完成地理分析。缺少必要信息时简短提问，明确方法、单位和成果；不猜测文件路径、坐标系或任务成功。回复简洁，优先说明实际成果、方法和关键参数；不输出大段内部标识符。'}:undefined);
  await mount('dsh-session-persistence-jsonl',{root:join(home,'sessions'),compression:'none'});
  const providerPlugin=await mount('dsh-llm-pi-ai',{providers:modelConfig.providers||{}});
  await mount('dsh-compaction-basic');
  await mount('dsh-agent-loop',{agents:[],maxParallelToolCalls:2});
  registerAssistant(root,{workspaceRoot,clientVersion:pkg.version},api,{defineTool});
  root.on('session/event',(session,event)=>{const rec=sessions.get(session.id);if(rec)rec.projection.event(event);notify(session.id);});
  let pendingConfig=null,applying=null,closed=false;
  const modelOptions=()=>({provider:modelConfig.provider||'',model:modelConfig.model||'',...(modelConfig.maxTokens?{maxTokens:modelConfig.maxTokens}:{})});
  function applyWhenIdle(){
    if(closed||applying||!pendingConfig||[...records.values()].some(rec=>rec.agent.status!=='idle'))return applying;
    const next=pendingConfig;pendingConfig=null;
    applying=Promise.resolve().then(async()=>{
      if(JSON.stringify(next.providers)!==JSON.stringify(modelConfig.providers||{})){
        providerPlugin.update({providers:next.providers},true);
        await providerPlugin.await();
      }
      modelConfig=next;
      for(const rec of records.values()){
        rec.projection.state({...modelOptions(),configured:Boolean(next.model)});
        notify(rec.agent.id);
      }
    }).finally(()=>{applying=null;});
    return applying;
  }
  function finishPending(){
    void applyWhenIdle()?.catch(()=>{
      for(const rec of records.values()){
        rec.projection.state({error:'模型配置应用失败，请检查模型配置页'});
        notify(rec.agent.id);
      }
    });
  }
  root.on('agent/request',()=>Promise.resolve(modelOptions()));
  root.on('agent/status',({agent})=>{
    sessions.get(agent.id)?.projection.state({status:agent.status});notify(agent.id);
    if(agent.status==='idle')queueMicrotask(finishPending);
  });
  root.on('agent/assistant-stream',({agent,frame})=>{
    const rec=sessions.get(agent.id);if(!rec)return;
    if(frame.type==='start')rec.projection.clearPartial();
    if(frame.type==='chunk'&&frame.chunk?.type==='text-delta')rec.projection.append(frame.chunk.delta??frame.chunk.text??'');
    if(frame.type==='end')rec.projection.clearPartial();
    notify(agent.id);
  });
  root.on('agent/error',({agent,error})=>{const rec=sessions.get(agent.id);if(rec)rec.projection.state({error:error.message});notify(agent.id);});
  async function open(projectId){
    if(!/^[A-Za-z0-9-]{1,128}$/.test(projectId))throw new Error('工程编号无效');
    if(records.has(projectId))return records.get(projectId);
    if(opening.has(projectId))return opening.get(projectId);
    const promise=(async()=>{
      await api.data({path:'/v1/projects/'+projectId+'/context'});
      const id='gis-'+projectId,cwd=join(workspaceRoot,projectId);await mkdir(cwd,{recursive:true});
      const saved=await root.sessionPersistence.stat(id);
      await applying;
      const options=modelOptions();
      const handle=saved?await root.agents.resume({resumeSessionId:id,agentOptions:options}):await root.agents.create({sessionId:id,agentOptions:options,meta:{cwd}});
      const rec={...handle,projectId,projection:createChatProjection({project_id:projectId,session_id:handle.agent.id,status:handle.agent.status,provider:modelConfig.provider,model:modelConfig.model,configured:!!modelConfig.model})};rec.projection.seed(handle.agent.session.snapshotEvents());records.set(projectId,rec);sessions.set(id,rec);
      const response=await routes.get('/api/geospace/context').fetch(new Request('http://localhost/api/geospace/context',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({project_id:projectId,session_id:id})}));
      if(!response.ok){records.delete(projectId);sessions.delete(id);await handle.dispose();throw new Error('GIS 工程会话绑定失败');}
      return rec;
    })().finally(()=>opening.delete(projectId));opening.set(projectId,promise);return promise;
  }
  function snapshot(rec){return rec.projection.snapshot();}
  return {root,open,snapshot,update(rec,after){return rec.projection.update(after);},
    async reloadModelConfig(next){
      pendingConfig=next;
      await applying;
      await applyWhenIdle();
      return {pending:Boolean(pendingConfig)};
    },
    subscribe(rec,fn){const id=rec.agent.id,set=listeners.get(id)||new Set();listeners.set(id,set);set.add(fn);return()=>{set.delete(fn);if(!set.size)listeners.delete(id);};},
    async send(rec,text,references=[]){if(rec.agent.status!=='idle')throw new Error('助手仍在处理中，请等待或停止本轮。');if(typeof text!=='string'||!text.trim()||text.length>24000)throw new Error('消息为空或过长');if(!Array.isArray(references)||references.length>16)throw new Error('最多引用16项工程数据');
      const labels=[];for(const reference of references){const response=await routes.get('/api/geospace/references').fetch(new Request('http://localhost/api/geospace/references',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({session_id:rec.agent.id,action:'resolve',reference})}));const value=await response.json();if(!response.ok)throw new Error(value.error);labels.push(value.display_text);}
      await applying;
      if(!modelConfig.model)throw new Error('尚未配置模型，请打开模型配置');
      if(pendingConfig)throw new Error('其他工程的对话完成后将应用模型配置，请稍后发送');
      if(rec.agent.status!=='idle')throw new Error('助手仍在处理中，请等待或停止本轮。');
      text=text.trim()+(labels.length?String.fromCharCode(10,10)+labels.join(String.fromCharCode(10)):'');rec.projection.state({error:null});rec.agent.followup(createUserMessage({content:[{type:'text',text}],source:{kind:'user'}}));await root.sessionPersistence.flush();},
    async cancel(rec){rec.agent.cancel({kind:'user'});await rec.agent.whenIdle();await root.sessionPersistence.flush();},
    async cancelAll(){await Promise.all([...records.values()].map(rec=>this.cancel(rec)));},
    async close(){closed=true;await applying?.catch(()=>{});for(const rec of records.values())await rec.dispose();await root.sessionPersistence.flush();await root.fiber.dispose();}
  };
}
