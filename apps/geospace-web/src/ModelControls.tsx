import React from 'react';

export function EffortSelect({value,disabled,onChange}:{value?:string;disabled?:boolean;onChange:(value:string)=>void}){
  return <select aria-label="思考强度" title="自动沿用供应商默认策略。更高强度可能增加响应时间和用量，实际支持情况由供应商决定。" disabled={disabled} value={value||''} onChange={e=>onChange(e.target.value)}>
    <option value="">自动</option><option value="low">低</option><option value="medium">中</option><option value="high">高</option>
  </select>;
}

export type ModelUsage={provider:string;model:string;used:number;capacity?:number};

export function UsageSummary({usage}:{usage:ModelUsage}){
  const {used,capacity}=usage;
  const ratio=capacity?used/capacity:null;
  const percent=ratio==null?'':ratio>0&&ratio<.0001?'<0.01%':
    ratio.toLocaleString('zh-CN',{style:'percent',maximumFractionDigits:ratio<.01?2:1});
  return <div className="app-model-usage" data-warning={ratio!=null&&ratio>=.8}>
    <span>上次请求 · {used.toLocaleString('zh-CN')} token{capacity?' / '+capacity.toLocaleString('zh-CN'):''}</span>
    {ratio!=null&&<><progress aria-label="上次请求上下文占用" max={1} value={Math.min(1,ratio)}/>{percent}</>}
  </div>;
}
