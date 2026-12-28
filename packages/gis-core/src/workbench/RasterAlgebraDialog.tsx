import {useTaskSubmission} from './useTaskSubmission.ts';
import {TaskSubmissionFooter} from './TaskSubmissionFooter.tsx';
import React,{useRef,useState} from 'react';
import type {Content,Project,Tool} from './api.ts';
import {toolName} from './api.ts';
import {useFloatingWindow} from './useFloatingWindow.tsx';
import {useDockedPanel} from './WorkspaceViews.tsx';
import {NamedRasterInputs,RasterGridFields} from './RasterGridFields.tsx';
import {algebraFormError,isDiscreteBand,gridDefaults,rasterLayers,rasterMethods,rasterRef,resourceKey} from './rasterGridForm.mjs';

export function RasterAlgebraDialog({tool,project,contents,offset,onClose,onAccepted,onViewTask,initialLayerId,dockedRight,onToggleFloat}: {tool:Tool;project:Project;contents:Record<string,Content>;offset:number;onClose:()=>void;onAccepted:()=>void;onViewTask?:(id:string)=>void;initialLayerId?:string;dockedRight?:boolean;onToggleFloat?:()=>void}){
  const ref=useRef<HTMLElement>(null),header=useFloatingWindow(ref, Boolean(dockedRight)),align=tool.id==='raster.align';
  const docked=useDockedPanel(),isDocked=docked||Boolean(dockedRight);
  const layers:Project['layers']=rasterLayers(project,contents),initial=layers.find(l=>l.id===initialLayerId)||layers[0];
  const [inputMode,setInputMode]=useState('single'),[gridMode,setGridMode]=useState(align?'custom':'same');
  const [draft,setValues]=useState<any>(()=>({source:rasterRef(initial),resampling:align?'average':'nearest',minimum_valid_coverage:0,...(align?{band:1,grid:gridDefaults(initial?contents[initial.id]?.descriptor:undefined)}:{expression:''})}));
  const [name,setName]=useState(toolName(tool)+'结果');
  const submission=useTaskSubmission(project.id,onAccepted);
  const busy=submission.busy||!!submission.receipt;
  const [position]=useState({left:12+offset*16,top:52+offset*16});
  const change=(key:string,value:any)=>setValues((old:any)=>({...old,[key]:value}));
  const source=layers.find(l=>resourceKey(l.resource)===resourceKey(draft.source));
  const discrete=align && source && isDiscreteBand(contents[source.id]?.descriptor,draft.band);
  const values=discrete?{...draft,resampling:'nearest',minimum_valid_coverage:0}:draft;
  const validation=algebraFormError(values,layers,contents,align);
  function inputModeChange(mode:string){setInputMode(mode);setValues((old:any)=>{const {source,rasters,band,...rest}=old;return mode==='single'?{...rest,source:rasterRef(initial)}:{...rest,rasters:initial?[{...rasterRef(initial),alias:'R1',band:1}]:[]};});}
  function gridModeChange(mode:string){
    setGridMode(mode);setValues((old:any)=>{const {grid,reference,...rest}=old;return {...rest,...(mode==='custom'?{grid:gridDefaults(source?contents[source.id]?.descriptor:undefined)}:mode==='reference'?{reference:rasterRef(initial)}:{})};});
  }
  const payload={tool_id:tool.id,implementation_id:'python',input:values,output_name:name};
  return <section ref={ref} role={isDocked?'region':'dialog'} data-workspace-panel={isDocked||undefined} aria-label={toolName(tool)+'工具'} className="gs-tool gs-raster-algebra" style={isDocked?undefined:position}>
    <header {...(isDocked?{}:header)}><span>{toolName(tool)}</span>{!docked&&<div className="gs-tool-header-actions">{onToggleFloat&&<button type="button" className="gs-tool-mode-btn" onClick={onToggleFloat} aria-label={dockedRight?'切换为浮动窗口':'停靠到右侧面板'} title={dockedRight?'弹出为浮动窗口':'停靠到右侧面板'}>{dockedRight?'↗':'⇥'}</button>}<button onClick={onClose} aria-label="关闭工具窗口">×</button></div>}</header>
    <p className="gs-description">{align?'将栅格真正重投影到精确的公共网格，保留有效数据和 NoData。':'直接引用多个图层计算；网格不一致时选择明确的目标网格和重采样方法。'}</p>
    <fieldset className="gs-tool-fields gs-tool-parameters" disabled={busy}>
      {!align&&<label><span>输入方式</span><select aria-label="栅格计算输入方式" value={inputMode} onChange={e=>inputModeChange(e.target.value)}><option value="single">单影像波段（B1、B2）</option><option value="multiple">多个图层（命名变量）</option></select></label>}
      {align||inputMode==='single'?<><label><span>输入栅格</span><select aria-label="输入栅格" value={resourceKey(values.source)} onChange={e=>change('source',rasterRef(layers.find(l=>resourceKey(l.resource)===e.target.value)))}><option value="">选择栅格</option>{layers.map(l=><option key={l.id} value={resourceKey(l.resource)}>{l.name}</option>)}</select></label>{align&&<label><span>波段</span><input aria-label="输入波段" type="number" min={1} max={source?contents[source.id]?.descriptor?.count:16} step={1} value={values.band} onChange={e=>change('band',e.target.value===''?'':Number(e.target.value))}/></label>}</>:<NamedRasterInputs layers={layers} contents={contents} value={values.rasters} onChange={(value:any)=>change('rasters',value)}/>}
      {!align&&<label><span>栅格表达式</span><textarea aria-label="栅格表达式" spellCheck={false} value={values.expression} placeholder={inputMode==='single'?'where(B1 > 0, B1, 0)':'(R1 + R2 + R3) / 3'} onChange={e=>change('expression',e.target.value)}/></label>}
      <label><span>目标网格</span><select aria-label="目标网格方式" value={gridMode} onChange={e=>gridModeChange(e.target.value)}>{!align&&<option value="same">沿用输入网格（须完全一致）</option>}<option value="reference">复用参考栅格</option><option value="custom">指定坐标系、范围和像元大小</option></select></label>
      {gridMode==='reference'&&<><label><span>参考栅格</span><select aria-label="参考栅格" value={resourceKey(values.reference)} onChange={e=>change('reference',rasterRef(layers.find(l=>resourceKey(l.resource)===e.target.value)))}><option value="">选择参考栅格</option>{layers.map(l=><option key={l.id} value={resourceKey(l.resource)}>{l.name}</option>)}</select></label><small className="gs-muted">输出完整复用参考栅格的坐标系、原点、像元大小和行列数。</small></>}
      {gridMode==='custom'&&<RasterGridFields value={values.grid} onChange={(value:any)=>change('grid',value)}/>}
      {gridMode!=='same'&&<><label><span>重采样方法</span><select aria-label="重采样方法" disabled={Boolean(discrete)} value={values.resampling} onChange={e=>setValues((old:any)=>({...old,resampling:e.target.value,minimum_valid_coverage:0}))}>{Object.entries(rasterMethods).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>{discrete&&<small role="status">此波段是分类或质量掩膜，只使用最近邻，避免生成原数据中不存在的类别值。</small>}{values.resampling==='average'&&<label><span>有效源覆盖比例</span><input aria-label="有效源覆盖比例" type="number" min={0} max={1} step="any" value={values.minimum_valid_coverage} onChange={e=>change('minimum_valid_coverage',e.target.value===''?'':Number(e.target.value))}/><small className="gs-muted">0：只要存在有效贡献；0.5：至少一半源覆盖有效。范围之外始终为 NoData。</small></label>}</>}
      <p className="gs-muted">参与公式的波段取共同有效像元；无数据和除零等非有限结果保持 NoData，原始比例/偏移只应用一次。</p>
      <label><span>结果名称</span><input aria-label="结果名称" value={name} onChange={e=>setName(e.target.value)}/></label>
    </fieldset>
    {validation&&<p role="status" className="gs-error">{validation}</p>}
    <TaskSubmissionFooter submission={submission} payload={payload} disabled={Boolean(validation)} onViewTask={onViewTask} hint="结果保存到当前工程" action="运行分析"/>
  </section>;
}
