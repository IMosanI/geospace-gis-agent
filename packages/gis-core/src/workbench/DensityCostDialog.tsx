import {useTaskSubmission} from './useTaskSubmission.ts';
import {TaskSubmissionFooter} from './TaskSubmissionFooter.tsx';
import React,{useRef,useState} from 'react';
import {toolName} from './api.ts';
import type {Content,Project,Tool} from './api.ts';
import {useFloatingWindow} from './useFloatingWindow.tsx';
import {useDockedPanel} from './WorkspaceViews.tsx';
import {RasterGridFields} from './RasterGridFields.tsx';
import {rasterLayers,rasterRef,resourceKey} from './rasterGridForm.mjs';
import {densityCostError,metricGridDefaults,roadRates} from './densityCostForm.mjs';

export function DensityCostDialog({tool,project,contents,offset,onClose,onAccepted,onViewTask,initialLayerId,dockedRight,onToggleFloat}:{tool:Tool;project:Project;contents:Record<string,Content>;offset:number;onClose:()=>void;onAccepted:()=>void;onViewTask?:(id:string)=>void;initialLayerId?:string;dockedRight?:boolean;onToggleFloat?:()=>void}){
  const element=useRef<HTMLElement>(null),header=useFloatingWindow(element, Boolean(dockedRight));
  const docked=useDockedPanel(),isDocked=docked||Boolean(dockedRight);
  const road=tool.id==='raster.road_cost',distance=tool.id==='raster.cost_distance';
  const allowed=road?['LineString','MultiLineString']:['Point','MultiPoint'];
  const vectors=project.layers.filter(l=>contents[l.id]?.kind==='vector'&&contents[l.id]?.descriptor?.geometry_types?.length&&contents[l.id].descriptor.geometry_types.every((type:string)=>allowed.includes(type)));
  const rasters:Project['layers']=rasterLayers(project,contents),initial=vectors.find(l=>l.id===initialLayerId)||vectors[0];
  const [gridMode,setGridMode]=useState(rasters.length?'reference':'custom'),[rateMode,setRateMode]=useState('uniform');
  const [values,setValues]=useState<any>(()=>({source:rasterRef(initial),...(distance?{cost:rasterRef(rasters[0]),band:1,connectivity:8,allow_corner_cutting:false}:{...(rasters.length?{reference:rasterRef(rasters[0])}:{grid:metricGridDefaults(initial?contents[initial.id]?.descriptor?.bbox:undefined)}),...(road?{background_cost:.6,road_cost:.12,all_touched:true}:{radius:1500,area_unit:'km2'})})}));
  const [rates,setRates]=useState<any[]>(Object.entries(roadRates));
  const [name,setName]=useState(toolName(tool)+'结果');
  const submission=useTaskSubmission(project.id,onAccepted);
  const busy=submission.busy||!!submission.receipt;
  const source=vectors.find(l=>resourceKey(l.resource)===resourceKey(values.source));
  const fields=source?contents[source.id]?.descriptor?.fields||[]:[];
  const request={...values,...(road&&rateMode==='class'?{class_costs:Object.fromEntries(rates)}:{})};
  const validation=(road&&rateMode==='class'&&(rates.some(([key])=>!key.trim())||new Set(rates.map(([key])=>key)).size!==rates.length)?'分类名称不能为空或重复':densityCostError(tool.id,request,project,contents)) || (road&&rateMode!=='uniform'&&!(rateMode==='class'?values.class_field:values.cost_field)?'请选择道路字段':'');
  const change=(key:string,value:any)=>setValues((old:any)=>({...old,[key]:value}));
  function selectMode(mode:string){setGridMode(mode);setValues((old:any)=>{const {grid,reference,...rest}=old;return {...rest,...(mode==='reference'?{reference:rasterRef(rasters[0])}:{grid:metricGridDefaults(source?contents[source.id]?.descriptor?.bbox:undefined)})};});}
  const payload={tool_id:tool.id,implementation_id:'python',input:request,output_name:name};
  const number=(key:string,label:string,min=0)=><label><span>{label}</span><input aria-label={label} type="number" step="any" min={min} value={values[key]??''} onChange={e=>change(key,e.target.value===''?undefined:Number(e.target.value))}/></label>;
  const rasterSelect=(key:string,label:string)=><label><span>{label}</span><select aria-label={label} value={resourceKey(values[key])} onChange={e=>change(key,rasterRef(rasters.find(l=>resourceKey(l.resource)===e.target.value)))}><option value="">选择栅格</option>{rasters.map(l=><option key={l.id} value={resourceKey(l.resource)}>{l.name}</option>)}</select></label>;
  return <section ref={element} className="gs-tool gs-raster-algebra" role={isDocked?'region':'dialog'} data-workspace-panel={isDocked||undefined} aria-label={toolName(tool)+'工具'} style={isDocked?undefined:{left:12+offset*16,top:52+offset*16}}>
    <header {...(isDocked?{}:header)}><span>{toolName(tool)}</span>{!docked&&<div className="gs-tool-header-actions">{onToggleFloat&&<button type="button" className="gs-tool-mode-btn" onClick={onToggleFloat} aria-label={dockedRight?'切换为浮动窗口':'停靠到右侧面板'} title={dockedRight?'弹出为浮动窗口':'停靠到右侧面板'}>{dockedRight?'↗':'⇥'}</button>}<button aria-label="关闭工具窗口" onClick={onClose}>×</button></div>}</header>
    <p className="gs-description">{distance?'从设施所在像元出发，按相邻像元平均阻力和中心距离求最小累计秒数。':road?'将道路转换为秒/米阻力面，可按类别或已有数值字段赋值；交叉位置取最低阻力。':'在像元中心精确计算固定半径四次核；核面体积等于点数或权重总和。'}</p>
    <fieldset className="gs-tool-fields" disabled={busy}>
      <label><span>{road?'道路线图层':'输入点图层'}</span><select aria-label="分析矢量图层" value={resourceKey(values.source)} onChange={e=>setValues((old:any)=>{const {weight_field,cost_field,class_field,...rest}=old;const source=rasterRef(vectors.find(l=>resourceKey(l.resource)===e.target.value));return {...rest,source,...(old.overlays?{overlays:old.overlays.filter((r:any)=>resourceKey(r)!==resourceKey(source))}:{})};})}><option value="">选择图层</option>{vectors.map(l=><option key={l.id} value={resourceKey(l.resource)}>{l.name}</option>)}</select></label>
      {road&&vectors.length>1&&<fieldset><legend>其他道路批次（可选）</legend>{vectors.filter(l=>resourceKey(l.resource)!==resourceKey(values.source)).map(l=><label key={l.id}><input type="checkbox" aria-label={'叠加道路批次 '+l.name} checked={values.overlays?.some((r:any)=>resourceKey(r)===resourceKey(l.resource))||false} onChange={e=>change('overlays',e.target.checked?[...(values.overlays||[]),rasterRef(l)]:(values.overlays||[]).filter((r:any)=>resourceKey(r)!==resourceKey(l.resource)))}/>{l.name}</label>)}<small>最多 7 个其他批次；重复数据会重复来源记录，请核对分批范围。</small></fieldset>}
      {distance?<>{rasterSelect('cost','阻力栅格（秒/米）')}{number('band','阻力波段',1)}<label><span>邻域</span><select aria-label="成本邻域" value={values.connectivity} onChange={e=>change('connectivity',Number(e.target.value))}><option value={8}>8 邻域（含对角）</option><option value={4}>4 邻域</option></select></label><label><input type="checkbox" checked={values.allow_corner_cutting} onChange={e=>change('allow_corner_cutting',e.target.checked)}/>允许对角跨越屏障角点</label>{number('maximum_cost','最大累计成本（秒，可选）')}<p className="gs-muted">NoData 为屏障，不可达或超出最大成本的像元输出 NoData；设施所在像元成本为零。输出是栅格近似，不包含单行、转向、拥堵、桥隧层级或像元内接入距离。</p></>:<>
        <label><span>目标网格</span><select aria-label="目标网格方式" value={gridMode} onChange={e=>selectMode(e.target.value)}><option value="reference">复用参考栅格</option><option value="custom">指定米制投影网格</option></select></label>
        {gridMode==='reference'?rasterSelect('reference','参考栅格'):<RasterGridFields value={values.grid} onChange={(grid:any)=>change('grid',grid)}/>}
        <p className="gs-muted">分析需要适合研究区的米制投影、无旋转网格。参考栅格仅提供完整网格；其 NoData 不作为分析掩膜。</p>
        {!road?<>{number('radius','搜索半径（米）')}<label><span>权重字段（可选）</span><select aria-label="核密度权重字段" value={values.weight_field||''} onChange={e=>change('weight_field',e.target.value||undefined)}><option value="">每个点权重 1</option>{fields.map((f:any)=><option key={f.name} value={f.name}>{f.name}</option>)}</select></label><label><span>密度面积单位</span><select aria-label="密度面积单位" value={values.area_unit} onChange={e=>change('area_unit',e.target.value)}><option value="km2">每平方千米</option><option value="m2">每平方米</option></select></label><p className="gs-muted">为避免边缘低估，请保留输出范围外至少一个搜索半径的 POI；不同分批的核密度可直接相加后再标准化。</p></>:<>
          {number('background_cost','非道路阻力（秒/米）')}{number('road_cost','默认道路阻力（秒/米）')}
          <label><span>道路赋值方式</span><select aria-label="道路赋值方式" value={rateMode} onChange={e=>{setRateMode(e.target.value);setValues((old:any)=>{const {cost_field,class_field,...rest}=old;return rest;});}}><option value="uniform">统一道路阻力</option><option value="numeric">已有阻力数值字段</option><option value="class">道路分类阻力表</option></select></label>
          {rateMode!=='uniform'&&<label><span>{rateMode==='class'?'分类字段':'阻力字段（秒/米）'}</span><select aria-label="道路赋值字段" value={(rateMode==='class'?values.class_field:values.cost_field)||''} onChange={e=>change(rateMode==='class'?'class_field':'cost_field',e.target.value||undefined)}><option value="">选择字段</option>{fields.map((f:any)=><option key={f.name} value={f.name}>{f.name}</option>)}</select></label>}
          {rateMode==='class'&&<fieldset><legend>分类阻力表</legend>{rates.map(([key,rate],i)=><div key={i} className="gs-raster-input-row"><input aria-label={'道路类别 '+(i+1)} value={key} onChange={e=>setRates(old=>old.map((r,j)=>j===i?[e.target.value,r[1]]:r))}/><input aria-label={'类别阻力 '+(i+1)} type="number" step="any" value={rate} onChange={e=>setRates(old=>old.map((r,j)=>j===i?[r[0],Number(e.target.value)]:r))}/><button aria-label={'删除道路类别 '+(i+1)} onClick={()=>setRates(old=>old.filter((_,j)=>j!==i))}>删除</button></div>)}<button onClick={()=>setRates(old=>[...old,['',.12]])}>＋ 添加道路类别</button><small>未列出的分类使用默认道路阻力；分类名称精确匹配。</small></fieldset>}
          <label><input type="checkbox" checked={values.all_touched} onChange={e=>change('all_touched',e.target.checked)}/>道路触及的所有像元均赋值</label><p className="gs-muted">道路可分批导入，在此选择其他批次一并栅格化，交叉取最低阻力；较粗像元会拓宽道路影响，90m 结果属于道路阻力近似。</p>
        </>}
      </>}
      <label><span>结果名称</span><input aria-label="结果名称" value={name} onChange={e=>setName(e.target.value)}/></label>
    </fieldset>
    {validation&&<p role="status" className="gs-error">{validation}</p>}
    <TaskSubmissionFooter submission={submission} payload={payload} disabled={Boolean(validation)} onViewTask={onViewTask} hint="结果保存到工程，来源和参数可追溯" action="运行分析"/>
  </section>;
}
