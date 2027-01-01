import React, {useEffect, useId, useLayoutEffect, useRef, useState} from 'react';

const paths = {
  plus:'M12 5v14M5 12h14', close:'M6 6l12 12M6 18L18 6', arrow:'M12 19V5m-7 7 7-7 7 7',
  down:'m6 9 6 6 6-6', check:'m5 12 4 4L19 6',
  data:'m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  upload:'M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4M12 15V4m-5 5 5-5 5 5',
  scope:'M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5M8 12a4 4 0 1 0 8 0 4 4 0 1 0-8 0',
  globe:'M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0m0 0h20M12 2c-6 6-6 14 0 20 6-6 6-14 0-20',
  plan:'M9 4H5v17h14V4h-4m-6-2h6v5H9zM9 11h6m-6 5h5',
  execute:'M12 2 4 5v6c0 5 3 8 8 11 5-3 8-6 8-11V5zM8.5 12l2.5 2.5 5-5',
  workflow:'M9 2h6v6H9zM3 16h6v6H3zm12 0h6v6h-6zM12 8v4m-6 4v-4h12v4',
  map:'M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2zM9 3v16m6-14v16',
  chart:'M4 3v17h17M9 15v-4m5 4V5m5 10V8',
  tasks:'M3 6l2 2 4-4m-6 12 2 2 4-4M12 6h9M12 16h9',
  desktop:'M3 4h18v13H3zM8 21h8m-4-4v4',
};
function Icon({name,size=18}:{name:keyof typeof paths;size?:number}){
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]}/></svg>;
}

function modelName(id:string){
  const short=id.split('/').pop()||id;
  return short.toLowerCase()==='deepseek-v4.1-flash'?'DeepSeek V4.1 Flash':short;
}

const directions=['自动','空间分析','遥感分析','学术制图','三维分析','科研复现'];
const modelPrompt='请为当前工程生成可审查的分析模型。按 GeoAgent 流程核对相关数据、坐标系、分辨率与单位，校验通过后保存草稿，暂不运行。分析目标：';
type Panel='add'|'references'|'mode'|'commands';
type Reference={project_id:string;type:string;id:string;name:string;version:string;indices?:number[]};
type ChatState={session_id:string;status:string;configured:boolean;model?:string};
type Props={
  channel?:any; state:ChatState|null; busy:boolean; waiting:boolean; plan:boolean; setPlan:(value:boolean)=>void;
  draft:string; setDraft:(value:string)=>void; input:React.RefObject<HTMLTextAreaElement>;
  selected:Reference[]; setSelected:React.Dispatch<React.SetStateAction<Reference[]>>;
  send:(body:object)=>void; stop:()=>void; onError:(message:string)=>void;
};
type Shortcut=[string,string,keyof typeof paths,()=>void];

export function AgentComposer({channel,state,busy,waiting,plan,setPlan,draft,setDraft,input,selected,setSelected,send,stop,onError}:Props){
  const full=!!channel?.full, running=state?.status==='running', locked=busy||running||waiting;
  const [mode,setMode]=useState('自动');
  const [panel,setPanel]=useState<Panel|null>(null);
  const [refs,setRefs]=useState<Reference[]|null>(null);
  const [filter,setFilter]=useState('');
  const composer=useRef<HTMLFormElement>(null), popup=useRef<HTMLDivElement>(null);
  const id=useId();
  const shortcuts:Shortcut[]=full?[
    ['/import','导入数据','upload',channel.upload],['/vector','获取矢量数据','globe',channel.vectors],
    ['/inspect','空间上下文','data',channel.inspect],['/diff','研究范围与时段','scope',channel.study],
    ['/compare','水位方案对比','chart',channel.compare],['/workflow','图形工作流编辑器','workflow',channel.workflow],
    ['/qgis','QGIS 桌面','desktop',channel.desktop],['/map','切换并排地图','map',channel.map],
    ['/figure','学术制图','map',channel.figure],['/tasks','任务与成果','tasks',channel.tasks],
    ['/plan','仅计划','plan',()=>setPlan(true)]
  ]:[];
  const matches=shortcuts.filter(([command])=>command.startsWith(draft.trim()));
  const exact=matches.find(([command])=>command===draft.trim());
  const canSend=!!draft.trim()&&!locked&&(panel!=='commands'||!!exact)&&(!!state?.configured||!!exact);
  const model=state?.model||'';
  const query=filter.trim().toLowerCase();
  const visibleRefs=panel==='references'?refs?.filter(r=>r.name.toLowerCase().includes(query)):null;
  const focus=()=>input.current?.focus({preventScroll:true});
  function close(restore=true){
    setPanel(null);
    if(restore)focus();
  }
  function openReferences(){
    if(!state||locked)return;
    setRefs(null);setFilter('');setPanel('references');
  }
  function runCommand([,,,execute]:Shortcut){
    close();setDraft('');execute();
  }
  useEffect(()=>{
    if(panel!=='references')return;
    const request=new AbortController();
    async function load(){
      try{
        const r=await fetch('/api/geospace/references',{method:'POST',headers:{'content-type':'application/json'},
          signal:request.signal,body:JSON.stringify({session_id:state?.session_id,action:'list'})});
        const result=await r.json();
        if(!r.ok)throw new Error(result.error||'无法读取工程数据');
        if(!request.signal.aborted)setRefs(result.references||[]);
      }catch(e:any){
        if(!request.signal.aborted){setPanel(null);onError(e.message);}
      }
    }
    void load();
    return ()=>request.abort();
  },[panel,state?.session_id]);
  useEffect(()=>{if(locked)setPanel(null)},[locked]);
  useEffect(()=>{setPanel(null)},[full]);
  useEffect(()=>{
    if(!panel)return;
    function outside(e:Event){
      if(!composer.current?.contains(e.target as Node))setPanel(null);
    }
    function escape(e:KeyboardEvent){
      if(e.key!=='Escape'||e.isComposing||e.keyCode===229)return;
      e.preventDefault();e.stopPropagation();close();
    }
    document.addEventListener('pointerdown',outside,true);
    document.addEventListener('focusin',outside,true);
    document.addEventListener('keydown',escape,true);
    return ()=>{
      document.removeEventListener('pointerdown',outside,true);
      document.removeEventListener('focusin',outside,true);
      document.removeEventListener('keydown',escape,true);
    };
  },[panel]);

  // The same conversation can move between a full page, a split view and a drawer.
  const layout=React.useCallback(()=>{
    const el=composer.current, field=input.current, chat=el?.parentElement;
    if(!chat||!field||!el?.clientWidth)return;
    const limit=Math.max(44,Math.min(168,chat.clientHeight*.32));
    const scroll=field.scrollTop;
    field.style.height='auto';
    field.style.height=Math.min(field.scrollHeight,limit)+'px';
    field.scrollTop=scroll;
    const above=el.getBoundingClientRect().top-chat.getBoundingClientRect().top;
    const overlap=above<190?Math.max(0,el.offsetHeight-54):0;
    el.style.setProperty('--composer-offset',overlap+'px');
    el.style.setProperty('--composer-space',Math.max(72,above+overlap-14)+'px');
  },[input]);
  useLayoutEffect(layout,[layout,draft,selected,channel?.scope,full]);
  useLayoutEffect(()=>{
    const el=composer.current;
    if(!el?.parentElement||typeof ResizeObserver==='undefined')return;
    const observer=new ResizeObserver(layout);
    observer.observe(el.parentElement);observer.observe(el);
    return ()=>observer.disconnect();
  },[layout]);
  useLayoutEffect(()=>{
    if(panel==='references')popup.current?.querySelector('input')?.focus();
    if(panel==='add'||panel==='mode')popup.current?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus({preventScroll:true});
  },[panel]);

  function navigate(event:React.KeyboardEvent){
    if(!panel||event.nativeEvent.isComposing||!['ArrowDown','ArrowUp'].includes(event.key))return;
    const items=Array.from(popup.current?.querySelectorAll<HTMLButtonElement>('button[data-option]:not(:disabled)')||[]);
    if(!items.length)return;
    event.preventDefault();
    const i=items.indexOf(document.activeElement as HTMLButtonElement);
    const next=event.key==='ArrowDown'?i+1:i<0?items.length-1:i-1;
    items[(next+items.length)%items.length].focus();
  }

  return <form ref={composer} className="agent-composer" aria-label="消息输入" onKeyDown={navigate} onSubmit={event=>{
    event.preventDefault();
    if(!canSend)return;
    if(exact){runCommand(exact);return;}
    close();
    const references=selected.map(({project_id,type,id,version,indices})=>({project_id,type,id,version,...(type==='selection'?{indices}:{})}));
    send({text:(full&&mode!=='自动'?'['+mode+'] ':'')+draft,references,plan,study:channel?.scope||undefined});
  }}>
    {panel&&<div className="composer-popover" id={id} ref={popup} data-panel={panel} role="group"
      aria-label={({add:'添加与工具',mode:'任务模式',references:'数据引用',commands:'快捷命令'})[panel]}>
      {panel==='add'&&<>
        {full&&<button type="button" data-option onClick={()=>{close(false);channel.upload()}}><Icon name="upload"/>导入数据<kbd>/import</kbd></button>}
        <button type="button" data-option disabled={!state} aria-label="引用图层或成果" onClick={openReferences}><Icon name="data"/>引用图层或成果<kbd>@</kbd></button>
        {full&&<>
          <button type="button" data-option onClick={()=>{close(false);channel.study()}}><Icon name="scope"/>研究范围与时段<kbd>/diff</kbd></button>
          <button type="button" data-option onClick={()=>{close(false);channel.vectors()}}><Icon name="globe"/>获取矢量数据<kbd>/vector</kbd></button>
        </>}
        <hr/>
        <button type="button" data-option onClick={()=>{setDraft((draft.trim()?draft+'\n':'')+modelPrompt);close()}}><Icon name="workflow"/>生成分析模型</button>
      </>}
      {panel==='mode'&&<>
        <div className="composer-caption">执行权限</div>
        {[false,true].map(value=><button key={String(value)} type="button" data-option aria-pressed={plan===value}
          onClick={()=>{setPlan(value);close()}}>
          <Icon name={value?'plan':'execute'}/><span>{value?'仅计划':'可执行'}<small>{value?'仅查询和预检，先确认方案':'允许调用工具处理工程'}</small></span>
          {plan===value&&<Icon name="check" size={16}/>}
        </button>)}
        {full&&<><hr/><div className="composer-caption">研究方向</div>
          <div className="composer-directions">{directions.map(d=><button key={d} type="button" data-option
            aria-pressed={mode===d} onClick={()=>{setMode(d);close()}}>{d}</button>)}</div></>}
      </>}
      {panel==='commands'&&matches.map(item=><button key={item[0]} type="button" data-option onClick={()=>runCommand(item)}>
        <Icon name={item[2]}/>{item[1]}<kbd>{item[0]}</kbd></button>)}
      {panel==='references'&&<>
        <div className="composer-search"><input type="search" aria-label="搜索图层或成果" placeholder="搜索图层或成果"
          value={filter} onChange={e=>setFilter(e.target.value)}
          onKeyDown={e=>{
            if(e.key!=='Enter'||e.nativeEvent.isComposing||e.keyCode===229)return;
            e.preventDefault();
            popup.current?.querySelector<HTMLButtonElement>('[data-reference]:not(:disabled)')?.click();
          }}/>
          <button type="button" aria-label="关闭引用" onClick={()=>close()}><Icon name="close"/></button></div>
        {!refs?<p role="status">正在读取工程数据…</p>:!visibleRefs?.length?<p>{refs.length?'没有匹配的数据':'工程中暂无可引用数据'}</p>:
          visibleRefs.map(ref=>{
            const added=selected.some(r=>r.type===ref.type&&r.id===ref.id);
            return <button key={ref.type+ref.id} type="button" data-option data-reference disabled={added} onClick={()=>{
              if(selected.length>=16){onError('最多引用 16 项工程数据');close();return}
              setSelected(prev=>[...prev,ref]);close();
            }}><Icon name="data"/><span>{ref.name}</span>{added&&<Icon name="check" size={16}/>}</button>;
          })}
        {full&&!filter&&<><hr/><button type="button" data-option onClick={()=>{close(false);channel.study()}}><Icon name="scope"/>研究范围与时段</button></>}
      </>}
    </div>}
    {(channel?.scope||selected.length>0)&&<div className="composer-chips" aria-label="已引用数据">
      {channel?.scope&&<span><Icon name="scope" size={15}/>空间方案 · {channel.scope.layers.length} 层{channel.scope.polygon?' · 冻结选区':''} {channel.scope.dates?.join(' 至 ')}
        <button type="button" onClick={channel.clear} aria-label="移除空间方案"><Icon name="close" size={14}/></button></span>}
      {selected.map((ref,index)=><span key={ref.id+ref.type}><Icon name="data" size={15}/>
        {ref.type==='selection'&&ref.indices?<details><summary>{ref.name} · {ref.indices.length} 个要素</summary><small>原始序号 {ref.indices.map(i=>i+1).join('、')}</small></details>:<span>{ref.name}</span>}
        <button type="button" onClick={()=>setSelected(prev=>prev.filter((_,i)=>i!==index))} aria-label={'取消引用'+ref.name}><Icon name="close" size={14}/></button></span>)}
    </div>}
    <textarea ref={input} aria-label="向 GIS 助手发送消息" value={draft} rows={2}
      onFocus={()=>{if(panel!=='commands')setPanel(null)}}
      onChange={e=>{
        const value=e.target.value, pos=e.target.selectionStart;
        if(!locked&&state&&!(e.nativeEvent as InputEvent).isComposing&&value===draft.slice(0,pos-1)+'@'+draft.slice(pos-1)&&
           (pos===1||!/[A-Za-z0-9._+-]/.test(value[pos-2]))){openReferences();return;}
        setDraft(value);
        setPanel(!locked&&full&&value.startsWith('/')&&shortcuts.some(([cmd])=>cmd.startsWith(value))?'commands':null);
      }}
      onKeyDown={event=>{
        if(event.key!=='Enter'||event.shiftKey||event.nativeEvent.isComposing||event.keyCode===229)return;
        event.preventDefault();
        if(panel==='commands'&&!exact){
          if(matches.length===1)runCommand(matches[0]);
          else popup.current?.querySelector<HTMLButtonElement>('[data-option]')?.focus();
          return;
        }
        event.currentTarget.form?.requestSubmit();
      }} placeholder={full?'描述空间任务，@ 引用数据，/ 查看命令':'描述地理任务，@ 引用数据'}/>
    <div className="composer-bar">
      <button type="button" className="composer-add" title="添加与工具" aria-label="添加与工具" disabled={locked}
        aria-expanded={panel==='add'} aria-controls={panel==='add'?id:undefined} onClick={()=>panel==='add'?close():setPanel('add')}><Icon name="plus" size={22}/></button>
      <button type="button" className="composer-mode" aria-label={'任务模式，'+(plan?'仅计划':'可执行')+(full?'，'+mode:'')}
        aria-expanded={panel==='mode'} aria-controls={panel==='mode'?id:undefined} data-plan={plan} disabled={locked}
        onClick={()=>panel==='mode'?close():setPanel('mode')}>
        <Icon name={plan?'plan':'execute'} size={17}/><span>{full&&mode!=='自动'?mode+' · ':''}{plan?'仅计划':'可执行'}</span><Icon name="down" size={14}/>
      </button>
      <span className="composer-model" role="status" title={state?.configured?model:undefined}>
        {waiting?'等待确认':running?'正在分析…':!state?'正在连接…':state.configured?modelName(model):'未配置模型'}
      </span>
      {running?<button type="button" className="composer-submit" aria-label="停止助手" title="停止助手" disabled={busy} onClick={stop}>
        <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><rect x="3.5" y="3.5" width="11" height="11" rx="2" fill="currentColor"/></svg></button>:
        <button type="submit" className="composer-submit" aria-label="发送" title="发送 (Enter)" disabled={!canSend}><Icon name="arrow" size={21}/></button>}
    </div>
  </form>;
}
