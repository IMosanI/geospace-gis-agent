import React from 'react';

export function EffortSelect({value,disabled,onChange}:{value?:string;disabled?:boolean;onChange:(value:string)=>void}){
  return <select aria-label="思考强度" title="自动沿用供应商默认策略。更高强度可能增加响应时间和用量，实际支持情况由供应商决定。" disabled={disabled} value={value||''} onChange={e=>onChange(e.target.value)}>
    <option value="">自动</option><option value="low">低</option><option value="medium">中</option><option value="high">高</option>
  </select>;
}

const windows=[8192,16384,32768,65536,131072,262144,524288,1048576];
const format=(n:number)=>n.toLocaleString('zh-CN');
const compact=(n:number)=>n%1000000===0?(n/1000000)+'M':n%1024===0?(n/1024)+'K':format(n);

export function ModelControls({state,disabled,change}:{state:any;disabled:boolean;change:(patch:object)=>void}){
  const capacity=state.contextWindow||state.nativeWindow||state.resolvedWindow;
  const used=state.lastTokens;
  const ratio=capacity&&used!=null?used/capacity:null;
  const detail=used==null?'等待供应商返回用量':'上次请求输入和输出共 '+format(used)+' token';
  const summary=detail+(capacity?'，窗口 '+format(capacity)+' token':'')+(state.maxTokens?'，单次最大输出 '+format(state.maxTokens)+' token':'');
  return <div className="chat-model-options">
    {state.modelEditable&&<>
      <label>思考<EffortSelect disabled={disabled} value={state.reasoningEffort} onChange={v=>change({reasoningEffort:v||null})}/></label>
      <label>上下文<select aria-label="上下文窗口" disabled={disabled} title="默认使用供应商报告的原生窗口。手动选择较小的窗口可限制历史上下文。" value={state.contextWindow||''} onChange={e=>change({contextWindow:Number(e.target.value)||null})}>
        <option value="">{state.nativeWindow?'原生 · '+compact(state.nativeWindow):'自动'}{!state.nativeWindow&&!state.contextWindow&&capacity?' · '+compact(capacity):''}</option>
        {state.contextWindow&&!windows.includes(state.contextWindow)&&<option value={state.contextWindow}>{compact(state.contextWindow)}</option>}
        {windows.filter(n=>!state.nativeWindow||n<state.nativeWindow||n===state.contextWindow).map(n=><option key={n} value={n} disabled={n<=state.maxTokens}>{compact(n)}</option>)}
      </select></label>
    </>}
    <span className="chat-budget" title={summary} aria-label={summary} data-warning={ratio!=null&&ratio>=0.8}>
      {ratio!=null&&<progress aria-label="上次请求上下文占用" value={Math.min(1,ratio)} max={1}/>}
      {used!=null?'上次 '+format(used)+(capacity?' / '+compact(capacity):' token')+(ratio!=null?' · '+Math.round(ratio*100)+'%':''):capacity?'窗口 '+compact(capacity):'等待用量'}
    </span>
  </div>;
}
