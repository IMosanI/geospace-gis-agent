import {AgentComposer} from './AgentComposer';
import {AssistantStudio,AssistantReceipt,useAssistantStudio} from '@geospace/gis-core/assistant-ui';
import {applyChatUpdate} from './chat-state.mjs';
import React, {useEffect, useRef, useState} from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

const ChatMessage=React.memo(function ChatMessage({message:m,latest}:{message:any;latest:boolean}){return m.role === 'tool' ? <AssistantReceipt message={m} latest={latest}/> : <article key={m.id} className={'chat-message ' + m.role}><small>{m.role === 'user' ? '你' : m.role === 'assistant' ? 'GIS 助手' : '运行记录'}</small><div>{m.role === 'assistant' ? <Markdown remarkPlugins={[remarkGfm]}>{m.text}</Markdown> : m.text}</div></article>;});

function readDraft(projectId: string) {
  try { return JSON.parse(localStorage.getItem('geospace:chat:' + projectId) || '{}'); }
  catch { return {}; }
}

function initialAnswers(card: any) {
  const init: Record<string, any> = {};
  for (const q of card?.questions || []) {
    if (q.default !== undefined) init[q.id] = q.default;
    else if (q.type === 'select' && q.options?.length) init[q.id] = q.options[0].value;
    else if (q.type === 'multiselect') init[q.id] = [];
    else if (q.type === 'boolean') init[q.id] = false;
    else init[q.id] = '';
  }
  return init;
}

export function StandaloneAssistant(props:any) {
  const studio=useAssistantStudio();
  const chat=<StandaloneConversation key={(props.project?.id||'none')+':'+(props.channel?.id||'')} {...props}/>;
  return studio||!props.project ? chat : <AssistantStudio project={props.project} activeLayer={props.activeLayer}>{chat}</AssistantStudio>;
}

function StandaloneConversation({project,agentDraft,unconfiguredFallback,channel,onUsage}: any) {
  const full=channel?.full;
  const thread=channel?.id||'';
  const suffix=thread?'?thread='+thread:'';
  const storageId=project?.id+suffix;
  const saved = readDraft(storageId);
  const [plan,setPlan]=useState(saved.plan===true);
  const input=useRef<HTMLTextAreaElement>(null);
  const [state, setState] = useState<any>(null);
  const [draft, setDraft] = useState(saved.text || '');
  const [selected, setSelected] = useState<any[]>(saved.references || []);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [answers, setAnswers] = useState<Record<string, any>>({});
  const [customInputs, setCustomInputs] = useState<Record<string, string>>({});
  const [answerNote, setAnswerNote] = useState('');
  const bottom=useRef<HTMLDivElement>(null),liveState=useRef<any>(null);

  useEffect(() => {
    if (!project) return;
    let source:EventSource,closed=false;liveState.current=null;setState(null);
    function connect(){
      source=new EventSource('/api/agent/projects/'+project.id+'/events'+suffix);
      source.onmessage=e=>{
        if(closed)return;
        try{const update=JSON.parse(e.data);if(update.project_id!==project.id)return;const value=applyChatUpdate(liveState.current,update);if(!value){source.close();connect();return;}liveState.current=value;setState(value);setError('');}
        catch{source.close();setError('助手消息同步失败，正在重新连接…');connect();}
      };
      source.onerror=()=>{if(!closed)setError('助手连接中断，正在重新连接…');};
    }
    connect();return()=>{closed=true;source.close();};
  }, [project?.id]);
  useEffect(() => {
    if (project) try{localStorage.setItem('geospace:chat:' + storageId, JSON.stringify({text: draft, references: selected,plan}));}catch{setError('无法保存本地草稿')}
  }, [storageId,draft,selected,plan]);

  const pendingQuestion = state?.pending_question || null;
  useEffect(() => {
    if (pendingQuestion) {
      setAnswers(initialAnswers(pendingQuestion));
      setCustomInputs({});
      setAnswerNote('');
    }
  }, [pendingQuestion?.id]);

  useEffect(() => { bottom.current?.scrollIntoView({block: 'end'}); }, [state?.messages?.length, state?.partial, pendingQuestion?.id]);

  const consumedDraft=useRef<string>();
  useEffect(()=>{
    if(!agentDraft?.id||consumedDraft.current===agentDraft.id)return;
    consumedDraft.current=agentDraft.id;
    if(agentDraft.references?.length){
      setSelected(items=>[
        ...items.filter(item=>!agentDraft.references.some((ref:any)=>ref.type===item.type&&ref.id===item.id)),
        ...agentDraft.references,
      ].slice(-16));
    }else if(agentDraft.text)setDraft((old:string)=>[old,agentDraft.text].filter(Boolean).join('\n\n'));
  },[agentDraft?.id]);

  useEffect(()=>{
    if(state?.model&&state.lastTokens!=null)onUsage?.({
      provider:state.provider,model:state.model,used:state.lastTokens,
      capacity:state.contextWindow||state.nativeWindow||state.resolvedWindow
    });
  },[onUsage,state?.model,state?.provider,state?.lastTokens,state?.contextWindow,state?.nativeWindow,state?.resolvedWindow]);

  async function action(name: string, body?: any) {
    setBusy(true);
    try {
      const r = await fetch('/api/agent/projects/' + project.id + '/' + name+suffix, {
        method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(body || {})
      });
      const value = await r.json();
      if (!r.ok) throw new Error(value.error);
      setError('');
      if (name === 'send') { channel?.rename(draft);channel?.clear?.();setDraft((old:string)=>old===draft?'':old); setSelected([]); }
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function submitQuestion(cancelled = false) {
    if (!pendingQuestion || busy) return;
    if (cancelled) {
      await action('answer', { question_id: pendingQuestion.id, cancelled: true });
      return;
    }
    const merged: Record<string, any> = {};
    for (const q of pendingQuestion.questions || []) {
      const custom = customInputs[q.id]?.trim();
      merged[q.id] = q.type === 'select' && custom ? custom : answers[q.id];
    }
    await action('answer', { question_id: pendingQuestion.id, answers: merged, ...(answerNote.trim() ? { note: answerNote.trim() } : {}) });
  }

  if (!project) return <div className="chat-empty">新建或选择工程后，在这里描述分析任务。</div>;
  const running = state?.status === 'running';
  const latestReceipt=state?.messages?.findLast((m:any)=>m.role==='tool'&&m.status==='done'&&['gis_run','gis_task','gis_result'].includes(m.name))?.id;
  return <section className="standalone-chat" aria-label="GIS 助手">
    <div className="chat-messages" aria-live="polite">
      {full&&state&&state.messages.length===0&&<div className="ga-start">
        <svg width="64" height="64" viewBox="0 0 64 64" aria-hidden="true"><g stroke="currentColor" fill="none" strokeWidth="2.5">{[0,1,2,3,4].map(n=><path key={n} transform={'translate('+n*6+' '+n*6+') scale('+(1-n*.18)+')'} d="M5 37C2 18 24 22 30 11C39 -3 64 12 57 31S35 65 22 57S8 50 5 37Z"/>)}</g></svg>
        <h2>想研究什么空间问题？</h2>
        <p>{project.name} · {project.layers.length} 个图层</p>
        <div>{[['检查空间数据','请检查工程中图层的坐标系、单位、分辨率和覆盖范围，列出可能影响分析的问题。'],['比较两期影像','请先检查两期影像的时间、范围和波段是否可比，再规划变化检测。'],['制作论文插图','为当前工程设计一张期刊专题图，先核对字段、分级方法、投影和版式。']].map(([label,q])=><button key={label} onClick={()=>{setDraft((v:string)=>v?v+'\n'+q:q);input.current?.focus()}}>{label} ↗</button>)}
        </div>
        {!state.configured&&<button className="ga-link" onClick={channel.configure}>配置对话模型</button>}
      </div>}
      {!state ? <p>正在连接助手…</p> : !full&&state.messages.length === 0 ? <div className="chat-empty gs-ai-welcome"><small>GIS 分析助手</small><h3>想用这份数据回答什么问题？</h3><p>先选一个起点，补全目标后再发送。已经做过的分析可在“项目成果”中查看。</p>{!draft.trim()&&<div className="gs-ai-prompts">
        <button type="button" onClick={()=>setDraft('请获取公开矢量数据，先预览范围、要素数量和来源。需要的行政区和类型是')}>获取公开矢量数据 <span aria-hidden="true">↗</span></button>
        <button type="button" onClick={()=>setDraft('请核对当前工程已登记图层的坐标系、单位和数据范围，列出可能影响叠加分析的问题。只做检查，不修改数据。')}>检查图层是否适合叠加 <span aria-hidden="true">↗</span></button>
        <button type="button" onClick={()=>setDraft('我想用当前工程制作一张专题图。请先核对图层字段和地图投影，帮我选择合适的分级、配色和图例。制图主题是：')}>规划一张专题图 <span aria-hidden="true">↗</span></button>
      </div>}</div> : null}
      {state?.messages?.map((message:any)=><ChatMessage key={message.id} message={message} latest={message.id===latestReceipt}/>)}
      {state?.partial && <article className="chat-message assistant"><small>GIS 助手</small><div>{state.partial}</div></article>}
      {pendingQuestion && <section className="chat-question-card" aria-label="参数确认">
        <header>
          <strong>{pendingQuestion.title || '请确认分析参数'}</strong>
          {pendingQuestion.reason && <p>{pendingQuestion.reason}</p>}
        </header>
        <div className="chat-question-list">
          {(pendingQuestion.questions || []).map((q: any) => <div key={q.id} className="chat-question-item">
            <label className="chat-question-label">
              <span>{q.label}{q.unit ? ` (${q.unit})` : ''}{q.required ? ' *' : ''}</span>
              {q.help && <small>{q.help}</small>}
            </label>
            {q.type === 'select' && <>
              <div className="chat-question-options" role="group" aria-label={q.label}>
                {(q.options || []).map((opt: any) => <button key={opt.value} type="button" className="chat-question-option"
                  aria-pressed={!customInputs[q.id] && String(answers[q.id] ?? '') === String(opt.value)}
                  onClick={() => { setCustomInputs(old => ({...old, [q.id]: ''})); setAnswers(old => ({...old, [q.id]: opt.value})); }}>
                  {opt.label}
                </button>)}
              </div>
              <input type="text" className="chat-question-custom" aria-label={q.label + ' 自定义值'} placeholder="或输入其他自定义值…"
                value={customInputs[q.id] || ''} onChange={e => setCustomInputs(old => ({...old, [q.id]: e.target.value}))}/>
            </>}
            {q.type === 'multiselect' && <div className="chat-question-options" role="group" aria-label={q.label}>
              {(q.options || []).map((opt: any) => {
                const picked = Array.isArray(answers[q.id]) ? answers[q.id] : [];
                const active = picked.includes(opt.value);
                return <button key={opt.value} type="button" className="chat-question-option" aria-pressed={active}
                  onClick={() => setAnswers(old => {
                    const prev = Array.isArray(old[q.id]) ? old[q.id] : [];
                    return {...old, [q.id]: prev.includes(opt.value) ? prev.filter((v: string) => v !== opt.value) : [...prev, opt.value]};
                  })}>{opt.label}</button>;
              })}
            </div>}
            {q.type === 'number' && <div className="chat-question-number">
              <input type="number" step="any" aria-label={q.label} placeholder={q.placeholder || '输入数值'}
                value={answers[q.id] ?? ''} onChange={e => setAnswers(old => ({...old, [q.id]: e.target.value}))}/>
              {q.unit && <span>{q.unit}</span>}
            </div>}
            {q.type === 'boolean' && <label className="chat-question-bool">
              <input type="checkbox" aria-label={q.label} checked={Boolean(answers[q.id])}
                onChange={e => setAnswers(old => ({...old, [q.id]: e.target.checked}))}/>
              <span>{answers[q.id] ? '是 / 启用' : '否 / 关闭'}</span>
            </label>}
            {q.type === 'text' && <input type="text" aria-label={q.label} placeholder={q.placeholder || '输入参数值'}
              value={answers[q.id] ?? ''} onChange={e => setAnswers(old => ({...old, [q.id]: e.target.value}))}/>}
          </div>)}
          <input type="text" className="chat-question-note" aria-label="参数确认补充说明" placeholder="补充说明（可选）…"
            value={answerNote} onChange={e => setAnswerNote(e.target.value)}/>
        </div>
        <div className="chat-question-actions">
          <button type="button" disabled={busy} onClick={() => void submitQuestion(true)}>跳过 / 取消</button>
          <button type="button" className="chat-question-submit" disabled={busy} onClick={() => void submitQuestion(false)}>确认并继续</button>
        </div>
      </section>}
      <div ref={bottom}/>
    </div>
    {(error || state?.error) && <p className="chat-error" role="alert">{error || state.error}</p>}
    {state && !state.configured && !running && !pendingQuestion && unconfiguredFallback}
    <AgentComposer channel={channel} state={state} busy={busy} waiting={!!pendingQuestion}
      plan={plan} setPlan={setPlan} draft={draft} setDraft={setDraft} input={input}
      selected={selected} setSelected={setSelected} onError={setError}
      send={body=>void action('send',body)} stop={()=>void action('stop')}/>
  </section>;
}
