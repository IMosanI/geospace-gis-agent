import {useTaskSubmission} from './useTaskSubmission.ts';
import {TaskSubmissionFooter} from './TaskSubmissionFooter.tsx';
import React,{useRef,useState} from 'react';
import {toolName} from './api.ts';
import {useFloatingWindow} from './useFloatingWindow.js';
import {useDockedPanel} from './WorkspaceViews.tsx';
import {NamedRasterInputs} from './RasterGridFields.tsx';
import {rasterLayers,rasterRef,resourceKey} from './rasterGridForm.mjs';
export function RasterEvaluationDialog({tool,project,contents,onClose,onAccepted,onViewTask,initialLayerId,dockedRight,onToggleFloat}:any){
 const element=useRef<HTMLElement>(null),header=useFloatingWindow(element, Boolean(dockedRight)),layers=rasterLayers(project,contents),initial=layers.find((l:any)=>l.id===initialLayerId)||layers[0],weighted=tool.id==='raster.weighted_mean';
 const docked=useDockedPanel(),isDocked=docked||Boolean(dockedRight);
 const [source,setSource]=useState<any>(rasterRef(initial)),[mask,setMask]=useState<any>(),[direction,setDirection]=useState('positive'),[constant,setConstant]=useState('zero'),[band,setBand]=useState(1),[rows,setRows]=useState<any[]>([]),[name,setName]=useState(toolName(tool)+'结果');
  const submission=useTaskSubmission(project.id,onAccepted);
  const busy=submission.busy||!!submission.receipt;
 const invalid=weighted?!rows.length||rows.some(r=>!r.id||!r.alias||!Number.isFinite(r.weight??1)||(r.weight??1)<0)||rows.reduce((s,r)=>s+(r.weight??1),0)<=0:!source?.id;
 const payload={tool_id:tool.id,input:weighted?{rasters:rows.map(r=>({...r,weight:r.weight??1}))}:{source,band,direction,constant_policy:constant,...(mask?{mask}:{})},output_name:name};
 return <section ref={element} className="gs-tool" role={isDocked?'region':'dialog'} data-workspace-panel={isDocked||undefined} aria-label={toolName(tool)} style={isDocked?undefined:{left:40,top:60}}><header {...(isDocked?{}:header)}><span>{toolName(tool)}</span>{!docked&&<div className="gs-tool-header-actions">{onToggleFloat&&<button type="button" className="gs-tool-mode-btn" onClick={onToggleFloat} aria-label={dockedRight?'切换为浮动窗口':'停靠到右侧面板'} title={dockedRight?'弹出为浮动窗口':'停靠到右侧面板'}>{dockedRight?'↗':'⇥'}</button>}<button onClick={onClose}>×</button></div>}</header><fieldset className="gs-tool-fields gs-tool-parameters" disabled={busy}>
 {weighted?<><NamedRasterInputs value={rows} layers={layers} contents={contents} onChange={setRows}/>{rows.map((r:any,i:number)=><label key={i}>{r.alias||'指标 '+(i+1)} 权重<input aria-label={'指标权重 '+(i+1)} type="number" min={0} step="any" value={r.weight??1} onChange={e=>setRows(old=>old.map((v,j)=>j===i?{...v,weight:Number(e.target.value)}:v))}/></label>)}<p>权重自动归一化；零权重不参与共同有效区。请先统一输入网格，需要标准化时先运行极差标准化。</p></>:<>
 <label>输入栅格<select value={resourceKey(source)} onChange={e=>setSource(rasterRef(layers.find((l:any)=>resourceKey(l.resource)===e.target.value)))}>{layers.map((l:any)=><option key={l.id} value={resourceKey(l.resource)}>{l.name}</option>)}</select></label><label>波段<input type="number" min={1} max={16} value={band} onChange={e=>setBand(Number(e.target.value))}/></label>
 <label>方向<select value={direction} onChange={e=>setDirection(e.target.value)}><option value="positive">正向：值越大得分越高</option><option value="negative">反向：值越小得分越高</option></select></label>
 <label>共同有效区<select value={resourceKey(mask)} onChange={e=>setMask(rasterRef(layers.find((l:any)=>resourceKey(l.resource)===e.target.value)))}><option value="">使用来源有效区</option>{layers.map((l:any)=><option key={l.id} value={resourceKey(l.resource)}>{l.name}</option>)}</select></label>
 <label>常量栅格<select value={constant} onChange={e=>setConstant(e.target.value)}><option value="zero">输出零（无区分信息）</option><option value="error">报错并停止</option></select></label></>}
 <label>成果名称<input value={name} onChange={e=>setName(e.target.value)} maxLength={200}/></label></fieldset><TaskSubmissionFooter submission={submission} payload={payload} disabled={invalid} onViewTask={onViewTask} hint="结果保存到当前工程" action="运行"/></section>;
}
