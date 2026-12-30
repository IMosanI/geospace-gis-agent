import React from 'react';

import type {EnginePlan, ModelGraph, ModelStep} from '../../contracts.generated';

const availability = {
  registered: '已注册', configured: '已配置，未探测原生运行时',
  workbench_required: '需要工作台确认', runtime_checked: '原生运行时可用',
};
function engine(id:string) {
  return id==='python'?'Python':id==='qgis'?'QGIS':id==='arcpy'?'ArcPy':id;
}
export function EngineReview({graph,plan,order}:{graph:ModelGraph;plan?:Record<string,EnginePlan>;order:string[]}) {
  if(!plan || !order?.some(id=>plan[id])) return null;
  return <details className="gs-engine-review" open>
    <summary>当前画板：{graph.name} · 节点引擎计划</summary>
    <ol>{order.filter(id=>plan[id]).map(id=>{
      const item=plan[id]; const label=graph.nodes.find(n=>n.id===id)?.label||id;
      return <li key={id}><strong>{label}</strong>：{engine(item.implementation_id)}{item.engine_version?' '+item.engine_version:''}
        {' · '+(item.location==='browser'?'浏览器':'GIS 服务')+' · '+availability[item.availability]}
        {item.algorithm_id?' · '+item.algorithm_id:''}
        <small>{item.tool_id} v{item.tool_version} · {item.selection==='explicit'?'手动指定':'工具默认'}</small>
      </li>;
    })}</ol>
    <small>检查不执行算法、不生成成果。运行后的实际实现和版本见节点记录。</small>
  </details>;
}
export function EngineReceipt({step,plan}:{step:ModelStep;plan?:EnginePlan}) {
  if(step.cached_artifact_id)return <small title={step.cached_artifact_id}>复用缓存 · {plan?engine(plan.implementation_id):''} · {step.cached_artifact_id.slice(0,8)}</small>;
  const receipt=step.execution;
  if(!receipt) return plan?<small>计划：{engine(plan.implementation_id)}</small>:null;
  if(receipt.mode==='empty_shortcut') return <small>空输入：未调用 {engine(receipt.implementation_id)} 原生算法</small>;
  return <small>实际：{engine(receipt.implementation_id)}
    {receipt.engine_version?' '+receipt.engine_version:'（未报告运行时版本）'}
    {receipt.algorithm_id?' · '+receipt.algorithm_id:''}
    {plan&&plan.implementation_id!==receipt.implementation_id?' · 与原计划不同':''}
  </small>;
}
