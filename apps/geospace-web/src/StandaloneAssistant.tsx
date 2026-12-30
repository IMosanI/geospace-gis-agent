import {ModelControls} from './ModelControls';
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

function StandaloneConversation({project,agentDraft,unconfiguredFallback,channel}: any) {
  const full=channel?.full;
  const thread=channel?.id||'';
  const suffix=thread?'?thread='+thread:'';
  const storageId=project?.id+suffix;
  const saved = readDraft(storageId);
  const [plan,setPlan]=useState(saved.plan===true);
  const [mode,setMode]=useState('自动');
  const input=useRef<HTMLTextAreaElement>(null);
  const [state, setState] = useState<any>(null);
  const [draft, setDraft] = useState(saved.text || '');
  const [selected, setSelected] = useState<any[]>(saved.references || []);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [refs, setRefs] = useState<any[] | null>(null);
  const referencePanel=useRef<HTMLDivElement>(null);
  const loadingRefs=useRef<AbortController|null>(null);
  const [refPending,setRefPending]=useState(false);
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

  const [modelNote,setModelNote]=useState('');
  async function changeModel(patch:object){
    if(busy||!state?.modelEditable)return;
    setBusy(true);setModelNote('');
    try{
      const response=await fetch('/api/app/model-config',{method:'PATCH',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({provider:state.provider,model:state.model,...patch})});
      const result=await response.json();
      if(!response.ok)throw new Error(result.error||'更新失败');
      if(result.pending)setModelNote('已保存，其他工程对话结束后应用。');
    }catch(e:any){setModelNote(e.message||'模型设置更新失败');}
    finally{setBusy(false);}
  }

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

  function closeReferences(focus=true) {
    loadingRefs.current?.abort();
    loadingRefs.current=null;
    setRefs(null);setRefPending(false);
    if(focus)input.current?.focus({preventScroll:true});
  }
  const refsOpen=refs!==null;
  useEffect(()=>{
    if(!refsOpen)return;
    const escape=(event:KeyboardEvent)=>{
      if(event.key!=='Escape'||event.isComposing)return;
      event.preventDefault();event.stopPropagation();closeReferences();
    };
    const outside=(event:PointerEvent)=>{
      const target=event.target;
      if(target instanceof Element && !target.closest('[data-reference-toggle]') &&
          !referencePanel.current?.contains(target))closeReferences(false);
    };
    document.addEventListener('keydown',escape,true);
    document.addEventListener('pointerdown',outside,true);
    return ()=>{
      document.removeEventListener('keydown',escape,true);
      document.removeEventListener('pointerdown',outside,true);
      loadingRefs.current?.abort();
    };
  },[refsOpen]);

  async function listReferences() {
    if(refsOpen||loadingRefs.current){closeReferences();return;}
    const request=new AbortController();
    loadingRefs.current=request;
    setRefs([]);setRefPending(true);
    try {
      const r = await fetch('/api/geospace/references', {
        method: 'POST', headers: {'content-type': 'application/json'},
        signal:request.signal,body: JSON.stringify({session_id: state.session_id, action: 'list'})
      });
      const value = await r.json();
      if (!r.ok) throw new Error(value.error);
      if(!request.signal.aborted)setRefs(value.references||[]);
    } catch (e: any) { if(!request.signal.aborted){closeReferences(false);setError(e.message);} }
    finally{if(loadingRefs.current===request){loadingRefs.current=null;setRefPending(false);}}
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
  const commands:Record<string,()=>void>=full?{
    '/import':channel.upload,'/vector':channel.vectors,'/inspect':channel.inspect,'/compare':channel.compare,
    '/workflow':channel.workflow,'/diff':channel.study,'/qgis':channel.desktop,'/map':channel.map,'/figure':channel.figure,'/tasks':channel.tasks,'/plan':()=>setPlan(true)
  }:{};
  const running = state?.status === 'running';
  const latestReceipt=state?.messages?.findLast((m:any)=>m.role==='tool'&&m.status==='done'&&['gis_run','gis_task','gis_result'].includes(m.name))?.id;
  return <section className="standalone-chat" aria-label="GIS 助手">
    <div className="chat-tools" hidden={full}>
      <button disabled={!state || busy || running} data-reference-toggle aria-expanded={refsOpen} onClick={listReferences}>引用图层 / 成果</button>
      <button disabled={busy || !!draft.trim() || running} onClick={() => setDraft('请为当前工程生成可审查的分析模型。按 GeoAgent 流程核对相关数据、坐标系、分辨率与单位，校验通过后保存草稿，暂不运行。分析目标：')}>生成分析模型</button>
    </div>
    {refs && <div className="chat-references" role="region" aria-label="数据引用" ref={referencePanel}>
      <div className="chat-reference-head"><strong>数据引用</strong><button type="button" aria-label="关闭引用" title="关闭引用 (Esc)" onClick={()=>closeReferences()}>×</button></div>
      <div className="chat-reference-list">
      {full&&<button type="button" onClick={()=>{closeReferences(false);channel.study()}}>@ 当前地图范围、行政区和研究时段</button>}
      {refPending?<p role="status">正在读取工程数据…</p>:refs.length === 0 ? <p>当前工程暂无可引用数据。</p> : refs.map((ref: any) => <button key={ref.id + ref.type} onClick={() => {
        if (selected.length >= 16) { setError('最多引用16项工程数据'); return; }
        setSelected(items => items.some(item => item.id === ref.id && item.type === ref.type) ? items : [...items, ref]);
        closeReferences();
      }}>{ref.name}</button>)}
      </div>
    </div>}
    <div className="chat-messages" aria-live="polite">
      {full&&state&&state.messages.length===0&&<div className="ga-start">
        <svg width="64" height="64" viewBox="0 0 64 64" aria-hidden="true"><g stroke="currentColor" fill="none" strokeWidth="2.5">{[0,1,2,3,4].map(n=><path key={n} transform={'translate('+n*6+' '+n*6+') scale('+(1-n*.18)+')'} d="M5 37C2 18 24 22 30 11C39 -3 64 12 57 31S35 65 22 57S8 50 5 37Z"/>)}</g></svg>
        <h2>想研究什么空间问题？</h2>
        <p>{project.name} · {project.layers.length} 个图层</p>
        <div>{[['检查空间数据','请检查工程中图层的坐标系、单位、分辨率和覆盖范围，列出可能影响分析的问题。'],['比较两期影像','请先检查两期影像的时间、范围和波段是否可比，再规划变化检测。'],['制作论文插图','为当前工程设计一张期刊专题图，先核对字段、分级方法、投影和版式。']].map(([label,q])=><button key={label} onClick={()=>{setDraft((v:string)=>v?v+'\n'+q:q);input.current?.focus()}}>{label} ↗</button>)}
        <button onClick={channel.vectors}>获取矢量数据 ↗</button>
        <button onClick={channel.study}>空间比较与交付 ↗</button>
        <button onClick={channel.compare}>对比淹没范围 ↗</button></div>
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
    <form onSubmit={e => {
      e.preventDefault();
      if (busy || running || !draft.trim()) return;
      if(full&&draft.trim().startsWith('/')){
        const command=commands[draft.trim()];
        if(Object.hasOwn(commands,draft.trim())){setDraft('');command();return}
      }
      if(!state?.configured)return;
      const references = selected.map(({project_id, type, id, version, indices}) => ({project_id, type, id, version,...(type==='selection'?{indices}:{})}));
      void action('send', {text: (full&&mode!=='自动'?'['+mode+'] ':'')+draft, references,plan,study:channel?.scope||undefined});
    }}>
      {full&&draft.startsWith('/')&&<div className="ga-shortcuts">{Object.keys(commands).filter(s=>s.startsWith(draft.trim())).map(s=><button type="button" key={s} onClick={()=>{setDraft('');commands[s]()}}>{s}</button>)}</div>}
      {channel?.scope&&<div className="ga-scope">已引用空间方案 · {channel.scope.layers.length} 层 {channel.scope.polygon?' · 冻结选区':''} {channel.scope.dates?.join(' 至 ')}<button type="button" onClick={channel.clear}>移除</button></div>}
      {selected.length > 0 && <div className="chat-selected" aria-label="已引用数据">{selected.map((ref, index) => <span className="chat-reference-chip" key={ref.id+ref.type}>
        {ref.type==='selection'?<details><summary>{ref.name} · {ref.indices.length} 个要素</summary><small>原始序号 {ref.indices.map((i:number)=>i+1).join('、')}</small></details>:<span>{ref.name}</span>}
        <button type="button" onClick={() => setSelected(items => items.filter((_, n) => n !== index))} aria-label={'取消引用' + ref.name}>×</button>
      </span>)}</div>}
      <textarea ref={input} aria-label="向 GIS 助手发送消息" value={draft} onChange={e=>{
        if(full&&state&&!running&&!busy&&e.target.value===draft+'@'){void listReferences();return}
        setDraft(e.target.value)
      }}
        onKeyDown={event=>{
          if(event.key!=='Enter'||event.shiftKey||event.nativeEvent.isComposing||event.keyCode===229)return;
          event.preventDefault();
          event.currentTarget.form?.requestSubmit();
        }} placeholder={full?"描述空间任务，输入 @ 引用图层，或 / 查看快捷命令…":"描述地理任务，或先引用工程数据…"} rows={3}/>
      {state?.configured&&<ModelControls state={state} disabled={busy||running||!!pendingQuestion} change={changeModel}/>}
      {modelNote&&<small role="status">{modelNote}</small>}
      <div className="chat-send">
        {full&&<><button type="button" aria-label="导入数据" onClick={channel.upload}>＋</button>
        <button type="button" disabled={!state||busy||running} data-reference-toggle aria-expanded={refsOpen} onClick={listReferences}>@ 引用</button><button type="button" onClick={channel.study}>范围</button>
        <select aria-label="研究方向" value={mode} onChange={e=>setMode(e.target.value)}>{['自动','空间分析','遥感分析','学术制图','三维分析','科研复现'].map(m=><option key={m}>{m}</option>)}</select></>}
        {channel&&<button type="button" disabled={running||busy} title="仅允许查询和预检" aria-pressed={plan} onClick={()=>setPlan(!plan)}>{plan?'仅计划':'可执行'}</button>}
        <small>{pendingQuestion ? '等待确认参数…' : running ? '正在分析…' : state?.configured ? '主模型 · ' + state.model : '未配置模型 · 可查看项目成果'}</small>{running ? <button type="button" disabled={busy} onClick={() => void action('stop')}>停止助手</button> : <button type="submit" disabled={busy || (!state?.configured&&!Object.hasOwn(commands,draft.trim())) || !draft.trim()}>发送</button>}</div>
    </form>
  </section>;
}
