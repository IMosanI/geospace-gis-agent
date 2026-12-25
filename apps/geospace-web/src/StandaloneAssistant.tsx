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
  const chat=<StandaloneConversation key={props.project?.id||'none'} {...props}/>;
  return studio||!props.project ? chat : <AssistantStudio project={props.project} activeLayer={props.activeLayer}>{chat}</AssistantStudio>;
}

function StandaloneConversation({project,agentDraft,unconfiguredFallback}: any) {
  const saved = readDraft(project?.id);
  const [state, setState] = useState<any>(null);
  const [draft, setDraft] = useState(saved.text || '');
  const [selected, setSelected] = useState<any[]>(saved.references || []);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [refs, setRefs] = useState<any[] | null>(null);
  const [answers, setAnswers] = useState<Record<string, any>>({});
  const [customInputs, setCustomInputs] = useState<Record<string, string>>({});
  const [answerNote, setAnswerNote] = useState('');
  const bottom=useRef<HTMLDivElement>(null),liveState=useRef<any>(null);

  useEffect(() => {
    if (!project) return;
    let source:EventSource,closed=false;liveState.current=null;setState(null);
    function connect(){
      source=new EventSource('/api/agent/projects/'+project.id+'/events');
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
    if (project) localStorage.setItem('geospace:chat:' + project.id, JSON.stringify({text: draft, references: selected}));
  }, [project?.id, draft, selected]);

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

  async function action(name: string, body?: any) {
    setBusy(true);
    try {
      const r = await fetch('/api/agent/projects/' + project.id + '/' + name, {
        method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(body || {})
      });
      const value = await r.json();
      if (!r.ok) throw new Error(value.error);
      setError('');
      if (name === 'send') { setDraft(''); setSelected([]); }
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function listReferences() {
    try {
      const r = await fetch('/api/geospace/references', {
        method: 'POST', headers: {'content-type': 'application/json'},
        body: JSON.stringify({session_id: state.session_id, action: 'list'})
      });
      const value = await r.json();
      if (!r.ok) throw new Error(value.error);
      setRefs(value.references);
    } catch (e: any) { setError(e.message); }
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
    <div className="chat-tools">
      <button disabled={!state || busy || running} onClick={listReferences}>引用图层 / 成果</button>
      <button disabled={busy || !!draft.trim() || running} onClick={() => setDraft('请为当前工程生成可审查的分析模型。按 GeoAgent 流程核对相关数据、坐标系、分辨率与单位，校验通过后保存草稿，暂不运行。分析目标：')}>生成分析模型</button>
    </div>
    {refs && <div className="chat-references">
      <button onClick={() => setRefs(null)}>关闭引用</button>
      {refs.length === 0 ? <p>当前工程暂无可引用数据。</p> : refs.map((ref: any) => <button key={ref.id + ref.type} onClick={() => {
        if (selected.length >= 16) { setError('最多引用16项工程数据'); return; }
        setSelected(items => items.some(item => item.id === ref.id && item.type === ref.type) ? items : [...items, ref]);
        setRefs(null);
      }}>{ref.name}</button>)}
    </div>}
    <div className="chat-messages" aria-live="polite">
      {!state ? <p>正在连接助手…</p> : state.messages.length === 0 ? <div className="chat-empty gs-ai-welcome"><small>GIS 分析助手</small><h3>想用这份数据回答什么问题？</h3><p>先选一个起点，补全目标后再发送。已经做过的分析可在“项目成果”中查看。</p>{!draft.trim()&&<div className="gs-ai-prompts">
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
    <form onSubmit={e => {
      e.preventDefault();
      if (busy || running || !state?.configured || !draft.trim()) return;
      const references = selected.map(({project_id, type, id, version, indices}) => ({project_id, type, id, version,...(type==='selection'?{indices}:{})}));
      void action('send', {text: draft, references});
    }}>
      {selected.length > 0 && <div className="chat-selected" aria-label="已引用数据">{selected.map((ref, index) => <span className="chat-reference-chip" key={ref.id+ref.type}>
        {ref.type==='selection'?<details><summary>{ref.name} · {ref.indices.length} 个要素</summary><small>原始序号 {ref.indices.map((i:number)=>i+1).join('、')}</small></details>:<span>{ref.name}</span>}
        <button type="button" onClick={() => setSelected(items => items.filter((_, n) => n !== index))} aria-label={'取消引用' + ref.name}>×</button>
      </span>)}</div>}
      <textarea aria-label="向 GIS 助手发送消息" value={draft} onChange={e => setDraft(e.target.value)}
        onKeyDown={event=>{
          if(event.key!=='Enter'||event.shiftKey||event.nativeEvent.isComposing||event.keyCode===229)return;
          event.preventDefault();
          event.currentTarget.form?.requestSubmit();
        }} placeholder="描述地理任务，或先引用工程数据…" rows={3}/>
      <div className="chat-send"><small>{pendingQuestion ? '等待确认参数…' : running ? '正在分析…' : state?.configured ? '主模型 · ' + state.model : '未配置模型 · 可查看项目成果'}</small>{running ? <button type="button" disabled={busy} onClick={() => void action('stop')}>停止助手</button> : <button type="submit" disabled={busy || !state?.configured || !draft.trim()}>发送</button>}</div>
    </form>
  </section>;
}
