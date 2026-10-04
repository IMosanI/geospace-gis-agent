import { useEffect,useState,useRef,useId } from 'react';
import { api } from '../lib/api';
import type { Artifact,DatasetDescriptor,RasterDescriptor,Run,WorkflowRequest } from '../types';
export function PlanPanel({service,datasets,captureView,onResult,onSaved}:{service:string;datasets:DatasetDescriptor[];captureView:()=>()=>boolean;onResult:(run:Run,artifact:Artifact)=>void;onSaved:()=>void}){
 const id=useId();const [rasters,setRasters]=useState<RasterDescriptor[]>([]);const [plans,setPlans]=useState<any[]>([]);
 const [goal,setGoal]=useState('计算NDVI，筛选大于等于0.4的像元，统计面积并制图');const [rasterId,setRasterId]=useState('');const [datasetId,setDatasetId]=useState('');
 const [threshold,setThreshold]=useState('');const [distance,setDistance]=useState('');const [plan,setPlan]=useState<any>(null);const [graphText,setGraph]=useState('');
 const [inputsChanged,setInputsChanged]=useState(false);const [busy,setBusy]=useState('');const [error,setError]=useState('');const [message,setMessage]=useState('');
 const alive=useRef(true);const revision=useRef(0);const busyRef=useRef(false);const refreshRevision=useRef(0);
 const refresh=async()=>{const token=++refreshRevision.current;const [a,b]=await Promise.all([api.rasters(),api.plans()]);if(alive.current&&token===refreshRevision.current){setRasters(a.rasters);setPlans(b.plans)}};
 useEffect(()=>{alive.current=true;void refresh().catch(cause=>{if(alive.current)setError(String(cause))});return()=>{alive.current=false;revision.current++;refreshRevision.current++}},[]);
 const edit=(work:()=>void)=>{revision.current++;setInputsChanged(true);setMessage('');work()};
 const operation=async(kind:'plan'|'execute')=>{
  if(busyRef.current)return;busyRef.current=true;setBusy(kind);setError('');setMessage('');const token=++revision.current;const ticket=captureView();
  const current=()=>alive.current&&token===revision.current&&ticket();
  try{
   if(kind==='plan'){
    const numeric=(value:string)=>{const number=Number(value);if(!value.trim()||!Number.isFinite(number))throw new Error('参数须为有限数值');return number};
    const next=await api.createPlan({goal,dataset_id:datasetId||undefined,raster_id:rasterId||undefined,threshold:threshold.trim()?numeric(threshold):undefined,distance_m:distance.trim()?numeric(distance):undefined});
    await refresh();
    if(current()){setInputsChanged(false);setPlan(next);setGraph(next.graph?JSON.stringify(next.graph,null,2):'');setMessage(next.graph?'计划已保存；核对步骤及参数后显式执行。':'当前模板不支持此描述。')}
   }else{
    if(!graphText)throw new Error('请先选择有任务图的计划');const graph=JSON.parse(graphText) as WorkflowRequest;
    const record=await api.createWorkflow(graph);onSaved();
    if(record.status!=='succeeded'||!record.final_artifact_id)throw new Error(record.error||'工作流失败，已保存逐步记录');
    const artifact=await api.artifact(record.final_artifact_id);const final=record.nodes.find(node=>node.artifact_id===record.final_artifact_id);if(!final?.run_id)throw new Error('最终运行记录缺失');const run=await api.run(final.run_id);
    if(current()){onResult(run,artifact);setMessage('已执行并保存流程 '+record.id+'；可在四步流程窗口的历史列表查看所有步骤。')}
   }
  }catch(cause){if(current())setError(String(cause))}finally{busyRef.current=false;if(alive.current)setBusy('')}
 };
 return <div className="analysis-layout"><div className="panel-stack analysis-panel"><div className="section-label">01 / 自然语言有界规划</div><p className="muted">Jev从有资源条件的三条模板中选择：NDVI统计与制图、LOS异常邻近设施、学校缓冲医院。代码绑定有类型任务图，不开放任意代码或自由模型参数执行。</p>
 <label className="field-label" htmlFor={id+'goal'}>任务目标</label><textarea id={id+'goal'} rows={3} value={goal} onChange={event=>edit(()=>setGoal(event.target.value))}/>
 <label className="field-label" htmlFor={id+'raster'}>栅格来源</label><select className="form-control" id={id+'raster'} value={rasterId} onChange={event=>edit(()=>setRasterId(event.target.value))}><option value="">无栅格上下文</option>{rasters.map(item=><option key={item.id} value={item.id}>{item.name} / {item.count}波段</option>)}</select>
 <label className="field-label" htmlFor={id+'vector'}>矢量 / 设施数据</label><select className="form-control" id={id+'vector'} value={datasetId} onChange={event=>edit(()=>setDatasetId(event.target.value))}><option value="">无矢量上下文</option>{datasets.map(item=><option key={item.id} value={item.id}>{item.name} / {item.feature_count}条</option>)}</select>
 <div className="panel-actions"><div><label className="field-label" htmlFor={id+'threshold'}>阈值覆盖（可选）</label><input className="form-control" id={id+'threshold'} type="number" step="any" value={threshold} onChange={event=>edit(()=>setThreshold(event.target.value))}/></div><div><label className="field-label" htmlFor={id+'distance'}>缓冲米数覆盖（可选）</label><input className="form-control" id={id+'distance'} type="number" step="any" value={distance} onChange={event=>edit(()=>setDistance(event.target.value))}/></div></div>
 <p className="muted">任务文字和所选资源的简短元信息发送至TypeSafe；不发送像元、完整要素或资产URI。真实InSAR源须先确认单位、方向、参考信息；未知语义使用独立工具。</p>
 <button className="wide-button secondary" disabled={!!busy||service!=='online'} onClick={()=>void operation('plan')}>Jev生成计划草稿 / 不执行</button>
 <div className="section-label spaced">02 / 已保存计划</div><select className="form-control" aria-label="选择保存计划" value={plan?.id||''} onChange={event=>edit(()=>{const next=plans.find(item=>item.id===event.target.value);setInputsChanged(false);setPlan(next||null);setGraph(next?.graph?JSON.stringify(next.graph,null,2):'')})}><option value="">选择记录</option>{plans.map(item=><option key={item.id} value={item.id}>{item.goal} / {item.decision.choice}</option>)}</select>
 {inputsChanged&&plan&&<p className="message">当前目标或来源已修改；重新生成计划或显式选择保存记录后执行。</p>}{plan&&<><p>{plan.decision.choice} · {plan.decision.model} · 置信度 {Math.round(plan.decision.confidence*100)}%</p>{plan.notes.map((note:string)=><p className="muted" key={note}>{note}</p>)}{plan.graph&&<table className="data-table"><thead><tr><th>步骤</th><th>能力</th><th>输入</th></tr></thead><tbody>{plan.graph.nodes.map((node:any)=><tr key={node.id}><td>{node.id}</td><td>{node.tool_id}</td><td><code>{JSON.stringify(node.input)}</code></td></tr>)}</tbody></table>}<details><summary>高级 / 编辑任务图草稿</summary><textarea aria-label="计划任务图JSON" rows={12} value={graphText} onChange={event=>{revision.current++;setGraph(event.target.value)}}/></details></>}
 </div><div className="analysis-footer"><div className="analysis-feedback" aria-live="polite">{busy&&<p role="status">{busy==='plan'?'Jev规划中':'流程执行中'}…</p>}{error&&<p className="message error" role="alert">{error}</p>}{message&&<p role="status">{message}</p>}</div><button className="wide-button primary" disabled={!!busy||service!=='online'||!graphText||inputsChanged} onClick={()=>void operation('execute')}>执行已检查的任务图</button></div></div>;
}
