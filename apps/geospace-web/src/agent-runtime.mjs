import {conversationKey,allowInPlan} from './agent-policy.mjs';
import {createChatProjection} from './chat-projection.mjs';
import {defineTool} from '@deepseek-ai/dsh-tools';
import pkg from '../package.json' with {type:'json'};
import {Context} from '@deepseek-ai/cordis';
import {createUserMessage} from '@deepseek-ai/dsh-llm';
import {randomUUID} from 'node:crypto';
import {mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {registerAssistant} from '@geospace/gis-core/agent';
import {runtimeProviders,modelDisplay,modelOptions as optionsFor} from './model-config.mjs';

export function visibleEvents(events){const projection=createChatProjection({});projection.seed(events);return projection.snapshot().messages;}

const QUESTION_TYPES=new Set(['select','multiselect','number','text','boolean']);

function normalizeQuestionList(raw){
  if(!Array.isArray(raw)||raw.length<1||raw.length>5)throw new Error('questions 必须包含 1 到 5 个问题');
  const seen=new Set();
  return raw.map((item,idx)=>{
    if(!item||typeof item!=='object'||Array.isArray(item))throw new Error('问题格式无效');
    const id=String(item.id||`q_${idx+1}`).trim();
    if(!id||seen.has(id))throw new Error(`问题 ID 无效或重复：${id}`);
    seen.add(id);
    const label=String(item.label||'').trim();
    if(!label)throw new Error(`问题 ${id} 缺少标题`);
    const rawOptions=Array.isArray(item.options)?item.options:[];
    const options=rawOptions.map(opt=>{
      if(opt&&typeof opt==='object'&&!Array.isArray(opt)){
        const value=String(opt.value??opt.label??'').trim();
        const optLabel=String(opt.label??opt.value??'').trim();
        return value?{value,label:optLabel||value}:null;
      }
      const value=String(opt??'').trim();
      return value?{value,label:value}:null;
    }).filter(Boolean);
    const type=QUESTION_TYPES.has(item.type)?item.type:(options.length?'select':'text');
    if((type==='select'||type==='multiselect')&&!options.length)throw new Error(`选择型问题 ${id} 至少需要一个选项`);
    return {
      id,
      label,
      type,
      options,
      ...(item.default!==undefined?{default:item.default}:{}),
      ...(typeof item.unit==='string'&&item.unit.trim()?{unit:item.unit.trim()}:{}),
      ...(typeof item.placeholder==='string'&&item.placeholder.trim()?{placeholder:item.placeholder.trim()}:{}),
      ...(typeof item.help==='string'&&item.help.trim()?{help:item.help.trim()}:{}),
      required:item.required!==false,
    };
  });
}

function sanitizeAnswers(questions,rawAnswers){
  if(!rawAnswers||typeof rawAnswers!=='object'||Array.isArray(rawAnswers))throw new Error('answers 必须是对象');
  const out={};
  for(const q of questions){
    const val=rawAnswers[q.id];
    const empty=val===undefined||val===null||(typeof val==='string'&&!val.trim())||(Array.isArray(val)&&!val.length);
    if(empty){
      if(q.required)throw new Error(`请填写或选择「${q.label}」`);
      continue;
    }
    if(q.type==='number'){
      const n=Number(val);
      if(!Number.isFinite(n))throw new Error(`「${q.label}」需要有效数字`);
      out[q.id]=n;
    }else if(q.type==='boolean'){
      if(typeof val!=='boolean')throw new Error('「'+q.label+'」需要明确的是或否');
      out[q.id]=val;
    }else if(q.type==='multiselect'){
      if(!Array.isArray(val))throw new Error(`「${q.label}」需要多选列表`);
      out[q.id]=val.map(v=>String(v));
    }else{
      out[q.id]=String(val).trim();
    }
  }
  return out;
}

export async function createAgentRuntime({api,routes,home,modelConfig,credentialStore}){
  const root=new Context(),records=new Map(),sessions=new Map(),opening=new Map(),listeners=new Map();
  const pendingQuestions=new Map(),questionQueues=new Map();
  const notify=id=>{for(const fn of listeners.get(id)||[])fn();};
  const workspaceRoot=join(home,'workspaces');
  root.provide('connection',{fetch:{register(route){routes.set(route.path,route);}}});
  root.provide('sessionController',{async resolveAgent(id){const rec=[...records.values()].find(r=>r.agent.id===id);return rec?{agent:rec.agent}:{error:{message:'会话未载入'}};}});
  if(credentialStore)root.provide('credentials',credentialStore.asService());
  async function mount(name,config){const module=await import('@deepseek-ai/'+name);const fork=root.plugin(module.default||module,config);await fork.await();return fork;}
  await mount('cordis-plugin-timer');
  for(const name of ['dsh-llm','dsh-session','dsh-system-prompt','dsh-tools','dsh-session-projection','dsh-agent','dsh-jobs-local','dsh-token-meter','dsh-llm-retry'])await mount(name,name==='dsh-system-prompt'?{includeHarnessIdentity:false,includeRuntimeContext:true,personaPrefix:'你是 GeoSpace GIS 助手。使用已登记的工程数据和 GIS 工具完成地理分析。当关键参数不确定、存在多种解释或缺少必填条件（如缓冲区距离与单位、目标坐标系、提取阈值、目标图层、立体拉伸高度或 InSAR LOS 语义等）时，调用 gis_ask_user 工具向用户发起简明的结构化选项/输入确认并等待回答，不猜测文件路径、坐标系或参数。回复简洁，优先说明实际成果、方法和关键参数；不输出大段内部标识符。'}:undefined);
  await mount('dsh-session-persistence-jsonl',{root:join(home,'sessions'),compression:'none'});
  let appliedProviders=runtimeProviders(modelConfig.providers||{},credentialStore);
  const providerPlugin=await mount('dsh-llm-pi-ai',{providers:appliedProviders});
  await mount('dsh-compaction-basic');
  await mount('dsh-agent-loop',{agents:[],maxParallelToolCalls:2});

  function clearPendingQuestion(projectId,rejectReason){
    const waiter=pendingQuestions.get(projectId);
    if(!waiter)return;
    pendingQuestions.delete(projectId);
    waiter.cleanup?.();
    const rec=records.get(projectId);
    if(rec){
      rec.projection.state({pending_question:null});
      notify(rec.agent.id);
    }
    if(rejectReason)waiter.reject(rejectReason);
  }

  function askUser(projectId,payload,signal){
    const prev=questionQueues.get(projectId)||Promise.resolve();
    const run=prev.catch(()=>{}).then(()=>new Promise((resolve,reject)=>{
      const rec=records.get(projectId);
      if(!rec)return reject(new Error('GIS 工程会话未打开'));
      if(signal?.aborted)return reject(signal.reason||new Error('已取消询问'));
      let questions;
      try{questions=normalizeQuestionList(payload?.questions);}
      catch(error){return reject(error);}
      const card={
        id:randomUUID(),
        project_id:rec.projectId,
        title:typeof payload?.title==='string'&&payload.title.trim()?payload.title.trim():'请确认分析参数',
        reason:typeof payload?.reason==='string'&&payload.reason.trim()?payload.reason.trim():'',
        questions,
        created_at:new Date().toISOString(),
      };
      const onAbort=()=>{clearPendingQuestion(projectId,signal?.reason||new Error('已取消参数确认'));};
      signal?.addEventListener('abort',onAbort,{once:true});
      pendingQuestions.set(projectId,{
        card,
        resolve,
        reject,
        cleanup:()=>signal?.removeEventListener('abort',onAbort),
      });
      rec.projection.state({pending_question:card});
      notify(rec.agent.id);
    }));
    const settled=run.catch(()=>{});
    questionQueues.set(projectId,settled);
    void settled.then(()=>{if(questionQueues.get(projectId)===settled)questionQueues.delete(projectId);});
    return run;
  }

  registerAssistant(root,{workspaceRoot,clientVersion:pkg.version,profile:'standalone',
    askUser:(pid,payload,signal,agent)=>askUser(sessions.get(agent?.id)?.key??pid,payload,signal),
    getStudy:agent=>sessions.get(agent?.id)?.study,
    authorizeTool(name,args,agent){
      const rec=sessions.get(agent?.id);
      if(!rec)throw new Error('未绑定工程会话');
      if(args.project_id&&args.project_id!==rec.projectId)throw new Error('请切换到对应工程后操作');
      if(rec.plan&&!allowInPlan(name,args))throw new Error('计划模式仅支持查询和预检，请先向用户展示方案。');
    }},api,{defineTool});
  root.on('session/event',(session,event)=>{const rec=sessions.get(session.id);if(rec)rec.projection.event(event);notify(session.id);});
  let pendingConfig=null,applying=null,closed=false;
  const modelOptions=()=>optionsFor(modelConfig);
  function applyWhenIdle(){
    if(closed||applying||!pendingConfig||[...records.values()].some(rec=>rec.agent.status!=='idle'))return applying;
    const next=pendingConfig;pendingConfig=null;
    applying=Promise.resolve().then(async()=>{
      const nextRuntimeProviders=runtimeProviders(next.providers||{},credentialStore);
      if(JSON.stringify(nextRuntimeProviders)!==JSON.stringify(appliedProviders)){
        providerPlugin.update({providers:nextRuntimeProviders},true);
        await providerPlugin.await();
        appliedProviders=nextRuntimeProviders;
      }
      modelConfig=next;
      for(const rec of records.values()){
        rec.projection.state(modelDisplay(modelConfig));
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
  async function open(projectId,thread){
    const key=conversationKey(projectId,thread);
    if(!/^[A-Za-z0-9-]{1,128}$/.test(projectId))throw new Error('工程编号无效');
    if(records.has(key))return records.get(key);
    if(opening.has(key))return opening.get(key);
    const promise=(async()=>{
      await api.data({path:'/v1/projects/'+projectId+'/context'});
      const id='gis-'+key,cwd=join(workspaceRoot,projectId);await mkdir(cwd,{recursive:true});
      const saved=await root.sessionPersistence.stat(id);
      await applying;
      const options=modelOptions();
      const handle=saved?await root.agents.resume({resumeSessionId:id,agentOptions:options}):await root.agents.create({sessionId:id,agentOptions:options,meta:{cwd}});
      const rec={...handle,key,projectId,projection:createChatProjection({project_id:projectId,session_id:handle.agent.id,status:handle.agent.status,...modelDisplay(modelConfig)})};rec.projection.seed(handle.agent.session.snapshotEvents());records.set(key,rec);sessions.set(id,rec);
      const response=await routes.get('/api/geospace/context').fetch(new Request('http://localhost/api/geospace/context',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({project_id:projectId,session_id:id})}));
      if(!response.ok){records.delete(key);sessions.delete(id);await handle.dispose();throw new Error('GIS 工程会话绑定失败');}
      return rec;
    })().finally(()=>opening.delete(key));opening.set(key,promise);return promise;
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
    async answer(rec,payload){
      const waiter=pendingQuestions.get(rec.key);
      if(!waiter||!payload||payload.question_id!==waiter.card.id)throw new Error('当前没有待确认的参数，或该问题已过期');
      if(payload.cancelled){
        clearPendingQuestion(rec.key);
        waiter.resolve({answered:false,cancelled:true,question_id:waiter.card.id,message:'用户取消或跳过了参数确认，请停止自动假设并等待下一步指令。'});
        return;
      }
      const answers=sanitizeAnswers(waiter.card.questions,payload.answers);
      const note=typeof payload.note==='string'&&payload.note.trim()?payload.note.trim().slice(0,2000):'';
      clearPendingQuestion(rec.key);
      waiter.resolve({answered:true,question_id:waiter.card.id,answers,...(note?{note}:{})});
    },
    async send(rec,text,references=[],plan=false,study){if(rec.agent.status!=='idle')throw new Error('助手仍在处理中，请等待或停止本轮。');if(typeof text!=='string'||!text.trim()||text.length>24000)throw new Error('消息为空或过长');if(!Array.isArray(references)||references.length>16)throw new Error('最多引用16项工程数据');
      const labels=[];for(const reference of references){const response=await routes.get('/api/geospace/references').fetch(new Request('http://localhost/api/geospace/references',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({session_id:rec.agent.id,action:'resolve',reference})}));const value=await response.json();if(!response.ok)throw new Error(value.error);labels.push(value.display_text);}
      await applying;
      if(!modelConfig.model)throw new Error('尚未配置模型，请打开模型配置');
      if(pendingConfig)throw new Error('其他工程的对话完成后将应用模型配置，请稍后发送');
      if(rec.agent.status!=='idle')throw new Error('助手仍在处理中，请等待或停止本轮。');
      if(study){
        const inspected=await api.data({method:'POST',path:'/v1/projects/'+rec.projectId+'/spatial-study',body:{...study,action:'inspect'}});
        study={...inspected.parameters,versions:inspected.versions};
        labels.push('空间比较方案（冻结输入和范围，仅用于 gis_inspect 或 gis_spatial_diff）'+JSON.stringify(study));
      }
      rec.study=study||null;
      rec.plan=plan===true;
      text=(rec.plan?'[计划模式] 只查询和预检，列出步骤、风险与预期成果，等待用户决定。\n':'')+text.trim()+(labels.length?String.fromCharCode(10,10)+labels.join(String.fromCharCode(10)):'');rec.projection.state({error:null});rec.agent.followup(createUserMessage({content:[{type:'text',text}],source:{kind:'user'}}));await root.sessionPersistence.flush();},
    async cancel(rec){clearPendingQuestion(rec.key,new Error('已停止助手'));rec.agent.cancel({kind:'user'});await rec.agent.whenIdle();await root.sessionPersistence.flush();},
    async cancelAll(){await Promise.all([...records.values()].map(rec=>this.cancel(rec)));},
    async close(){closed=true;for(const projectId of [...pendingQuestions.keys()])clearPendingQuestion(projectId,new Error('助手运行时已关闭'));await applying?.catch(()=>{});for(const rec of records.values())await rec.dispose();await root.sessionPersistence.flush();await root.fiber.dispose();}
  };
}
