import {Context} from '@deepseek-ai/cordis';
import {createUserMessage} from '@deepseek-ai/dsh-llm';
import {mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {registerAssistant} from '../../../plugins/dsh-geospace/src/assistant-host.mjs';

export function visibleEvents(events){
  const calls=new Map();const rows=[];
  const plain=value=>typeof value==='string'?value:(value||[]).filter(x=>x.type==='text').map(x=>x.text).join('\n');
  for(const event of events){
    const d=event.data;
    if(event.type==='user/message'&&d.source?.kind==='user')rows.push({id:event.seq,role:'user',text:plain(d.content)});
    if(event.type==='assistant/message'){const text=plain(d.message.content);if(text)rows.push({id:event.seq,role:'assistant',text,interrupted:!!d.interrupted});}
    if(event.type==='tool/call'){const row={id:event.seq,role:'tool',name:d.name,status:'running'};rows.push(row);calls.set(d.callId,row);}
    if(event.type==='tool/result'){const row=calls.get(d.message.toolCallId);if(row){row.status=d.message.isError?'failed':'done';row.result=plain(d.message.content);}}
    if(event.type==='turn/end'&&d.reason.kind!=='completed')rows.push({id:event.seq,role:'notice',text:d.reason.kind==='aborted'?'已停止助手。已提交的 GIS 任务请在任务列表单独取消。':d.reason.kind==='error'?'模型调用失败：'+d.reason.error.message:'本轮已结束：'+d.reason.kind});
  }
  return rows;
}

export async function createAgentRuntime({api,routes,home,modelConfig}){
  const root=new Context(),records=new Map(),opening=new Map(),listeners=new Map();
  const notify=id=>{for(const fn of listeners.get(id)||[])fn();};
  const workspaceRoot=join(home,'workspaces');
  root.provide('connection',{fetch:{register(route){routes.set(route.path,route);}}});
  root.provide('sessionController',{async resolveAgent(id){const rec=[...records.values()].find(r=>r.agent.id===id);return rec?{agent:rec.agent}:{error:{message:'会话未载入'}};}});
  async function mount(name,config){const module=await import('@deepseek-ai/'+name);const fork=root.plugin(module.default||module,config);await fork.await();}
  await mount('cordis-plugin-timer');
  for(const name of ['dsh-llm','dsh-session','dsh-system-prompt','dsh-tools','dsh-session-projection','dsh-agent','dsh-jobs-local','dsh-token-meter','dsh-llm-retry'])await mount(name,name==='dsh-system-prompt'?{includeHarnessIdentity:false,includeRuntimeContext:true,personaPrefix:'你是 GeoSpace GIS 助手。使用已登记的工程数据和 GIS 工具完成地理分析。缺少必要信息时简短提问，明确方法、单位和成果；不猜测文件路径、坐标系或任务成功。回复简洁，优先说明实际成果、方法和关键参数；不输出大段内部标识符。'}:undefined);
  await mount('dsh-session-persistence-jsonl',{root:join(home,'sessions'),compression:'none'});
  await mount('dsh-llm-pi-ai',{providers:modelConfig.providers||{}});
  await mount('dsh-compaction-basic');
  await mount('dsh-agent-loop',{agents:[],maxParallelToolCalls:2});
  registerAssistant(root,{workspaceRoot},api);
  root.on('session/event',(session)=>notify(session.id));
  root.on('agent/status',({agent})=>notify(agent.id));
  root.on('agent/assistant-stream',({agent,frame})=>{
    const rec=[...records.values()].find(r=>r.agent===agent);if(!rec)return;
    if(frame.type==='start')rec.partial='';
    if(frame.type==='chunk'&&frame.chunk?.type==='text-delta')rec.partial+=(frame.chunk.delta??frame.chunk.text??'');
    if(frame.type==='end')rec.partial='';
    notify(agent.id);
  });
  root.on('agent/error',({agent,error})=>{const rec=[...records.values()].find(r=>r.agent===agent);if(rec)rec.error=error.message;notify(agent.id);});
  async function open(projectId){
    if(!/^[A-Za-z0-9-]{1,128}$/.test(projectId))throw new Error('工程编号无效');
    if(records.has(projectId))return records.get(projectId);
    if(opening.has(projectId))return opening.get(projectId);
    const promise=(async()=>{
      await api.data({path:'/v1/projects/'+projectId+'/context'});
      const id='gis-'+projectId,cwd=join(workspaceRoot,projectId);await mkdir(cwd,{recursive:true});
      const saved=await root.sessionPersistence.stat(id);
      const options={provider:modelConfig.provider,model:modelConfig.model,...(modelConfig.maxTokens?{maxTokens:modelConfig.maxTokens}:{})};
      const handle=saved?await root.agents.resume({resumeSessionId:id,agentOptions:options}):await root.agents.create({sessionId:id,agentOptions:options,meta:{cwd}});
      const rec={...handle,projectId,partial:'',error:null};records.set(projectId,rec);
      const response=await routes.get('/api/geospace/context').fetch(new Request('http://localhost/api/geospace/context',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({project_id:projectId,session_id:id})}));
      if(!response.ok){records.delete(projectId);await handle.dispose();throw new Error('GIS 工程会话绑定失败');}
      return rec;
    })().finally(()=>opening.delete(projectId));opening.set(projectId,promise);return promise;
  }
  function snapshot(rec){return {project_id:rec.projectId,session_id:rec.agent.id,status:rec.agent.status,provider:modelConfig.provider,model:modelConfig.model,configured:!!modelConfig.model,messages:visibleEvents(rec.agent.session.snapshotEvents()),partial:rec.partial,error:rec.error};}
  return {root,open,snapshot,
    subscribe(rec,fn){const id=rec.agent.id,set=listeners.get(id)||new Set();listeners.set(id,set);set.add(fn);return()=>{set.delete(fn);if(!set.size)listeners.delete(id);};},
    async send(rec,text,references=[]){if(!modelConfig.model)throw new Error('尚未配置模型，请设置应用的模型配置后重新启动。');if(rec.agent.status!=='idle')throw new Error('助手仍在处理中，请等待或停止本轮。');if(typeof text!=='string'||!text.trim()||text.length>24000)throw new Error('消息为空或过长');if(!Array.isArray(references)||references.length>16)throw new Error('最多引用16项工程数据');
      const labels=[];for(const reference of references){const response=await routes.get('/api/geospace/references').fetch(new Request('http://localhost/api/geospace/references',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({session_id:rec.agent.id,action:'resolve',reference})}));const value=await response.json();if(!response.ok)throw new Error(value.error);labels.push(value.display_text);}
      text=text.trim()+(labels.length?String.fromCharCode(10,10)+labels.join(String.fromCharCode(10)):'');rec.error=null;rec.agent.followup(createUserMessage({content:[{type:'text',text}],source:{kind:'user'}}));await root.sessionPersistence.flush();},
    async cancel(rec){rec.agent.cancel({kind:'user'});await rec.agent.whenIdle();await root.sessionPersistence.flush();},
    async cancelAll(){await Promise.all([...records.values()].map(rec=>this.cancel(rec)));},
    async close(){for(const rec of records.values())await rec.dispose();await root.sessionPersistence.flush();await root.fiber.dispose();}
  };
}
