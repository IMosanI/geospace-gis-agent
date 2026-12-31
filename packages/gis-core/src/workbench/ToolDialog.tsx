import { useFloatingWindow } from "./useFloatingWindow";
import React, { useEffect, useRef, useState } from 'react';
import type { Content, Project, Task, Tool } from './api';
import { api, toolName, toolDescription } from './api';
import { CartographyDialog } from './CartographyDialog';
import { ExternalRasterPanel } from './ExternalRasterPanel';
import { RasterAlgebraDialog } from './RasterAlgebraDialog';
import {RasterEvaluationDialog} from './RasterEvaluationDialog';
import { DensityCostDialog } from './DensityCostDialog.tsx';
import { BrowserAnalysis } from './BrowserAnalysis';
import {useTaskSubmission} from './useTaskSubmission.ts';
import {TaskSubmissionFooter} from './TaskSubmissionFooter.tsx';
import { contractFor, engineOptions, supportsBrowser } from '../processing/contract.mjs';
import { rasterParameterError, browserRasterSourceError } from '../processing/raster-job.mjs';
import { formKind, initialScalarValue, parseIntegerList, parseNumberList, parseScalar, preferredLayer, queryFieldValues, referenceGeometryCompatible, toolGeometryTypes, resolveInput, validateForm } from './toolForm.mjs';
import {recipes,replayValues} from './taskReplay.mjs';
import {captureSelection, selectionInputField} from './selectionActions.mjs';
import {toolFormSchema} from './toolCatalog.mjs';
import {imageryBandError} from './toolForm.mjs';
import {useDockedPanel} from './WorkspaceViews';
import {rasterBands} from './rasterStyle.mjs';
import {isDiscreteBand} from './rasterGridForm.mjs';

const labels: Record<string, string> = {
  overlay:'叠加 / 连接图层',zones:'分区面图层',predicate:'空间关系',invert:'反选结果',join_type:'连接类型',match_mode:'匹配方式',target_field:'输入连接字段',join_field:'被连接字段',group_field:'分组字段',maximum_distance:'最大搜索距离（米）',tolerance:'简化容差（米）',iterations:'平滑次数',spacing:'采样间距（米）',include_end:'包含终点',cell_size:'目标单元大小',padding:'范围扩展距离（米）',distances:'缓冲半径列表（米）',expression:'栅格表达式',breaks:'分界值列表',new_values:'对应新值列表',unmatched:'未匹配像元',window_size:'邻域窗口边长（像元）',statistic:'统计量',ignore_nodata:'忽略 NoData',crop:'裁剪到掩膜范围',all_touched:'包括与边界接触的像元',connectivity:'连通方式',resampling:'重采样方法',
  tolerance_degrees: '简化容差（度）', source: '输入图层', target: '目标图层', left: '输入图层', right: '裁剪区域', mask: '裁剪区域', distance: '缓冲距离', unit: '单位', dissolve: '融合相邻缓冲区',
  band: '波段', band_a: '第一波段', band_b: '第二波段', index: '指数类型', red_band: '红光波段', nir_band: '近红外波段', quality_band: '质量波段', quality_values: '有效质量类别',
  red_scale: '红光比例系数', red_offset: '红光偏移量', nir_scale: '近红外比例系数', nir_offset: '近红外偏移量', threshold: '阈值', minimum: '最小值', maximum: '最大值',
  value: '比较值', field: '属性字段', bbox: '地理范围（WGS84）', title: '地图标题', color: '颜色', operator: '比较方式', min_area: '最小面积', regions: '区域图层',
  reference: '参考基准', sign: '方向约定', positive_direction: '正值方向', quantity: '形变量类型', dataset_id: '输入数据', target_crs: '目标坐标系', max_features: '最大要素数',
  absolute_threshold_mm: '形变绝对阈值（毫米）', max_regions: '最大区域数', elevation_unit: '高程单位', z_factor: '高程放大系数', azimuth: '光照方位角（度）', altitude: '光照高度角（度）',
  multidirectional: '多方向光照', flat_slope_deg: '平坦坡度阈值（度）', negative_reflectance: '负反射率处理',
  before: '前期图层', after: '后期图层', before_band: '前期波段', after_band: '后期波段',
  collection_id: 'GEE 数据集', start: '开始日期', end: '结束日期（不含）', band_preset: '波段组合方案',
  scale_m: '空间分辨率（米）', max_cloud_percent: '最大云量上限（%）', reducer: '合成方法',
  bins: '直方图分箱数', direction: '提取方向', value_min: '统计值域下限（可选）', value_max: '统计值域上限（可选）',
  minimum_valid_coverage: '有效源覆盖比例',
};
const optionLabels: Record<string, string> = { m: '米', km: '千米', mm: '毫米', cm: '厘米', ft: '英尺', 'us-ft': '美国测量英尺', degree: '度', percent: '百分比', eq: '等于', gt: '大于', lt: '小于', gte: '大于等于', lte: '小于等于', contains: '包含', intersects: '相交', toward: '朝向传感器', away: '远离传感器', velocity: '形变速率', displacement: '累计形变', 'mm/year': '毫米/年', 'm/year': '米/年', mask: '屏蔽负反射率像元', allow_clipped: '允许负值并裁切指数至 [-1, 1]', all_6band: '全6波段 (B2–B12)', water_4band: '水体4波段 (B3/4/8/11)', rgb_nir: '基础4波段 (B2/3/4/8)', median: '中值合成 (Median)', p25: '25%分位合成 (P25)', above: '大于等于阈值 (水体提取)', below: '小于等于阈值' };
const spectralLabels: Record<string, string[]> = { NDVI: ['A：近红外波段', 'B：红光波段'], NDWI: ['A：绿光波段', 'B：近红外波段'], MNDWI: ['A：绿光波段', 'B：短波红外波段（SWIR1）'], NDBI: ['A：短波红外波段', 'B：近红外波段'] };
Object.assign(optionLabels,{within:'在内部',contains:'包含',covers:'覆盖（含边界）',touches:'接触',overlaps:'重叠',disjoint:'不相交',left:'保留全部输入',inner:'仅保留匹配项',first:'首个匹配',all:'全部匹配（一对多）',nodata:'设为 NoData',keep:'保留原值',mean:'均值',sum:'总和',min:'最小值',max:'最大值',std:'总体标准差',range:'极差',count:'有效像元数',nearest:'最近邻',bilinear:'双线性',cubic:'三次卷积',average:'面积平均','4':'4 邻域（边相接）','8':'8 邻域（边或角相接）'});
Object.assign(optionLabels,{fastest:'最快路径与时间矩阵',shortest:'最短路径与距离矩阵',service:'时限内可达目的地',idw:'反距离加权（IDW）',tin:'线性三角网（TIN）',fill:'填洼',direction:'D8 流向',accumulation:'汇流累积',streams:'提取河网',watershed:'出口流域'});
function optionLabel(key: string, value: any) {
  if(key==='mode'&&value==='nearest')return '最近设施（时间）';
  if(key==='nulls')return value==='error'?'遇到空值停止':'排除并记录缺失行';
  if (key === 'reducer' && String(value) === 'mean') return '均值合成 (Mean)';
  return optionLabels[String(value)] || String(value);
}
const scalarLabels: Record<string, string> = { string: '字符串', number: '数值', boolean: '布尔值', null: '空值' };

function StandardToolDialog({ replay, tool, project, contents, offset, onClose, onAccepted, onViewTask, initialLayerId, defaultImplementation, fixedSelection, selection, onUseSelection, dockedRight, onToggleFloat }: { replay?:Task; tool: Tool; project: Project; contents: Record<string, Content>; offset: number; initialLayerId?: string; defaultImplementation?: string; fixedSelection?: {field:string;layerId:string;resource:any;count?:number}; selection?:any[]; onUseSelection?:(layerId:string,toolId:string)=>void; dockedRight?: boolean; onToggleFloat?: () => void; onClose: () => void; onAccepted: (task?:Task) => void; onViewTask?: (id:string)=>void }) {
  const floatingRef=useRef<HTMLElement>(null), headerProps=useFloatingWindow(floatingRef, Boolean(dockedRight));
  const docked = useDockedPanel();
  const isDocked = docked || Boolean(dockedRight);
  const schema = toolFormSchema(tool);
  const historic = replay && replayValues(replay,tool,project.layers);
  const [boundVersion,setBoundVersion]=useState(replay?.source_snapshot?.version);
  const draftKey='gs-draft:'+project.id+':'+(tool.catalog?.key||tool.id);
  const [hasDraft,setHasDraft]=useState(()=>!!localStorage.getItem(draftKey));
  const [recipeText,setRecipeText]=useState('');
  const [values, setValues] = useState<Record<string, any>>({}), [name, setName] = useState(toolName(tool) + '结果'), [publishLayer, setPublishLayer] = useState(true), [browserBusy, setBrowserBusy] = useState(false);
  const submission=useTaskSubmission(project.id,onAccepted);
  const busy=browserBusy||submission.busy||!!submission.receipt;
  const [listDrafts, setListDrafts] = useState<Record<string, string>>({}), [queryType, setQueryType] = useState('string');
  const browserContract = contractFor(tool);
  const [chosenEngine, chooseEngine] = useState<string | undefined>(defaultImplementation);
  const [registry, setRegistry] = useState<{toolId:string; entries:any[];failed?:boolean}>();
  useEffect(() => { chooseEngine(defaultImplementation); }, [tool.id, defaultImplementation]);
  useEffect(() => {
    const abort = new AbortController();
    api('GET','/v1/implementations',undefined,abort.signal).then(list => {
      if (!abort.signal.aborted) setRegistry({toolId:tool.id, entries:list.implementations.filter((i:any)=>i.tool_id===tool.id)});
    }).catch(() => {if(!abort.signal.aborted)setRegistry({toolId:tool.id,entries:[],failed:true});});
    return () => abort.abort();
  }, [tool.id]);
  const [position] = useState({ x: 12 + offset * 16, y: 52 + offset * 16 });

  const fields = Object.entries(schema.properties || {}).filter(([key]) => !['coordinate', 'geometry',...(tool.catalog?.hiddenFields||[])].includes(key) && !(key === 'dataset_id' && schema.properties.source));
  const options = project.layers.map(l => ({ ...l, kind: contents[l.id]?.kind || (l.resource.kind === 'raster' ? 'raster' : 'vector') }));
  function compatible(node: any, key?: string) {
    const kinds = node.properties?.kind?.enum || [node.properties?.kind?.const];
    const allowed=toolGeometryTypes(tool.id,key,node);
    const anchor=options.find(layer=>layer.resource.kind===values[node['x-geospace-max-dimension-from']]?.kind&&layer.resource.id===values[node['x-geospace-max-dimension-from']]?.id);
    return options.filter(l => kinds.includes(l.resource.kind) && (kinds.includes('raster') ? l.kind === 'raster' : l.kind === 'vector') &&
      referenceGeometryCompatible(node,contents[l.id]?.descriptor?.geometry_types,anchor?contents[anchor.id]?.descriptor?.geometry_types:[])&&
      (!allowed||contents[l.id]?.descriptor?.geometry_types?.every((kind:string)=>allowed.includes(kind)))&&
      (!((tool.id === 'vector.intersection' && key === 'right') || ['vector.difference','vector.dissolve'].includes(tool.id)) || contents[l.id]?.descriptor?.geometry_types?.every((kind: string) => ['Polygon', 'MultiPolygon'].includes(kind))));
  }
  function sourceContent(input: Record<string, any>) {
    const layer = options.find(l => input.source ? l.resource.kind === input.source.kind && l.resource.id === input.source.id : l.resource.kind === 'dataset' && l.resource.id === input.dataset_id);
    return layer ? contents[layer.id] : undefined;
  }
  const selectedContent = sourceContent(values), queryFields = selectedContent?.descriptor?.fields || [];
  const fieldLabel=(key:string)=>tool.id==='raster.jenks'&&key==='mask'?'共同有效区栅格（可选）':key==='cell_size'?(tool.id==='raster.resample'?'目标像元大小（栅格坐标系单位）':'网格边长（米）'):tool.id==='raster.index'&&['band_a','band_b'].includes(key)?spectralLabels[values.index]?.[key==='band_a'?0:1]||labels[key]:labels[key];
  const queryField = queryFields.find((field: any) => field.name === values.field);
  const bounds = selectedContent?.bounds || selectedContent?.descriptor?.bounds || selectedContent?.descriptor?.bbox;
  useEffect(() => {
    if(replay && historic){
      setValues(historic.input);
      setName((replay.request.output_name || toolName(tool)).slice(0,190)+' · 重跑');
      setPublishLayer(replay.request.publish_layer !== false);
      return;
    }
    const initial: Record<string, any> = {};
    for (const [key, raw] of fields) {
      const node = resolveInput(schema, raw), kind = formKind(key, node, tool.id);
      if (kind === 'reference' || key === 'dataset_id') {
        if(tool.id==='raster.jenks'&&key==='mask')continue;
        if(tool.id==='raster.change_matrix'&&key==='reference')continue;
        const list = key === 'dataset_id' ? options.filter(l => l.resource.kind === 'dataset') : compatible(node, key);
        if(tool.id==='network.route'&&list.length!==1)continue;
        const layer = preferredLayer(fixedSelection&&key!==fixedSelection.field?list.filter(item=>item.id!==fixedSelection.layerId):list, initialLayerId);
        if (layer) initial[key] = key === 'dataset_id' ? layer.resource.id : { kind: layer.resource.kind, id: layer.resource.id };
      } else if (kind !== 'unsupported') {
        const value = initialScalarValue(key, raw, node, schema.required?.includes(key));
        if (value !== undefined && !(tool.id.startsWith('insar.') && ['unit','quantity','positive_direction'].includes(key))) initial[key] = value;
      }
    }
    if (tool.id === 'vector.buffer') { initial.distance = 1000; initial.unit = 'm'; }
    if (tool.id === 'raster.clip') {
      const content = sourceContent(initial), extent = content?.bounds || content?.descriptor?.bounds;
      if (extent) initial.bbox = [...extent];
    }
    Object.assign(initial,tool.catalog?.defaults);
    if(fixedSelection)initial[fixedSelection.field]={kind:fixedSelection.resource.kind,id:fixedSelection.resource.id};
    setValues(initial); setListDrafts({}); setQueryType('string'); setPublishLayer(true);
  }, [tool.id]);
  useEffect(() => {
    if (tool.id === 'raster.clip' && bounds) setValues(v => v.bbox === undefined ? { ...v, bbox: [...bounds] } : v);
  }, [tool.id, values.source?.id, bounds]);
  useEffect(() => {
    if (tool.id !== 'vector.query' || !queryField || !Object.hasOwn(scalarLabels, queryField.type)) return;
    setQueryType(queryField.type);
    setValues(v => {
      if (!Object.hasOwn(v, 'value') || (queryField.type === 'null' ? v.value === null : typeof v.value === queryField.type)) return v;
      const next = { ...v }; delete next.value; return next;
    });
  }, [tool.id, values.field, queryField?.type]);
  const availableReferences = Object.fromEntries(fields.filter(([key, raw]) => formKind(key, resolveInput(schema, raw), tool.id) === 'reference').map(([key, raw]) => [key, compatible(resolveInput(schema, raw), key).map(layer => layer.resource)]));
  const sourceValid = values.source ? availableReferences.source?.some(ref => ref.kind === values.source.kind && ref.id === values.source.id) : !values.dataset_id || options.some(layer => layer.resource.kind === 'dataset' && layer.resource.id === values.dataset_id);
  useEffect(() => {
    if (sourceValid !== false) return;
    setValues(v => { const next = tool.id === 'vector.query' ? queryFieldValues(v, undefined) : { ...v }; delete next.source; delete next.dataset_id; if (tool.id === 'raster.clip') delete next.bbox; return next; });
  }, [tool.id, values.source?.kind, values.source?.id, values.dataset_id, sourceValid]);
  const listError = Object.entries(listDrafts).map(([key, draft]) => {const node=resolveInput(schema,schema.properties[key]);return formKind(key,node,tool.id)==='numbers'?parseNumberList(draft,{maxItems:node.maxItems??1000,integer:node.items?.type==='integer'}).error:parseIntegerList(draft,node.maxItems).error;}).find(Boolean);
  const rasterEngine = browserContract?.kind === 'raster';
  const descriptor = selectedContent?.descriptor;
  const gridError = rasterEngine && descriptor ? browserRasterSourceError(descriptor) : '';
  const discreteResample=tool.id==='raster.resample' && isDiscreteBand(descriptor,values.band);
  const entries = registry?.toolId === tool.id ? registry.entries : undefined;
  const engines = engineOptions(tool, entries ?? []);
  const serviceAvailable = engines.some(engine => engine.id === 'python' && engine.available);
  // Only choose a fallback confirmed by this tool's registry. Never submit or change an explicit choice.
  const recommended = gridError && serviceAvailable ? 'python' : browserContract?.id || 'python';
  const implementation = chosenEngine || recommended;
  const unavailableEngine = rasterEngine && !entries ? '正在查询执行引擎…' : rasterEngine && chosenEngine && chosenEngine !== browserContract?.id &&
    !engines.some(engine => engine.id === chosenEngine && engine.available)
    ? (entries ? '所选服务引擎当前不可用，请换用可用引擎。' : '尚未确认所选服务引擎可用，请检查服务连接。') : '';

  const frozenLayer=fixedSelection&&project.layers.find(layer=>layer.id===fixedSelection.layerId);
  const selectionError=fixedSelection&&(!frozenLayer||['kind','id','version'].some(key=>(frozenLayer.resource as any)[key]!==fixedSelection.resource[key]))?(fixedSelection.count === undefined ? '来源成果已变化，请从任务列表重新选择结果。' : '选择快照已移除或重新绑定，请重新准备选中要素分析。'):'';
  const bound = project.layers.find(l=>l.resource.kind===values.source?.kind && l.resource.id===values.source?.id);
  const fixedBand = descriptor?.bands?.find((band:{index:number}) => band.index===values.band);
  const replayError = replay && (!bound || bound.resource.version!==boundVersion)
    ? '请重新选择输入图层并核对参数。' : '';
  const validation = replayError || selectionError || unavailableEngine || listError || validateForm(schema, values, tool.id, queryFields, availableReferences) || imageryBandError(tool.id,values,selectedContent?.descriptor?.count) || (rasterEngine ? rasterParameterError(tool, values, selectedContent?.descriptor) || (implementation === contractFor(tool)?.id ? browserRasterSourceError(selectedContent?.descriptor) : '') : '');
  const sourceLayer = options.find(l => l.resource.kind === values.source?.kind && l.resource.id === values.source?.id);
  const selectedGroup = !fixedSelection && sourceLayer?.kind === 'vector' && selection?.length
    ? captureSelection(project, contents, selection, sourceLayer.id).find(group => group.layerId === sourceLayer.id) : undefined;
  const manualBands=React.useRef(new Set<string>(replay ? ['red_band','nir_band','band_a','band_b'] : []));
  const roles=selectedContent?.descriptor?.provenance?.spectral?.roles;
  useEffect(()=>{
    if(!roles||!['raster.ndvi','raster.index'].includes(tool.id))return;
    const ndvi=tool.id==='raster.ndvi';
    const pair:Record<string,string[]>={NDVI:['nir','red'],NDWI:['green','nir'],MNDWI:['green','swir1'],NDBI:['swir1','nir']};
    const names=ndvi?['red','nir']:pair[values.index];
    if(!names||!names.every(n=>roles[n]))return;
    setValues(v=>{
      const next={...v};
      (ndvi?['red_band','nir_band']:['band_a','band_b']).forEach((key,i)=>{
        if(!manualBands.current.has(key))next[key]=roles[names[i]];
      });
      return next;
    });
  },[tool.id,values.source?.id,values.index,roles]);
  function change(key: string, value: any, keepEmpty = false) {
    if(key===fixedSelection?.field)return;
    if(key==='source'){
      manualBands.current.clear();
      setBoundVersion(project.layers.find(l=>l.resource.kind===value?.kind && l.resource.id===value?.id)?.resource.version);
    }
    if(['red_band','nir_band','band_a','band_b'].includes(key))manualBands.current.add(key);
    setValues(v => {
      let next = { ...v };
      if (value === undefined || value === '' && !keepEmpty) delete next[key]; else next[key] = value;
      if (['source', 'dataset_id'].includes(key)) {
        if(tool.id.startsWith('vector.')&&tool.id!=='vector.query')for(const field of ['field','group_field','target_field'])delete next[field];
        if (tool.id === 'vector.query') next = queryFieldValues(next, undefined);
        if (tool.id === 'raster.clip') {
          const content = sourceContent(next), extent = content?.bounds || content?.descriptor?.bounds;
          if (extent) next.bbox = [...extent]; else delete next.bbox;
        }
      }
      if(key==='overlay'){delete next.join_field;if(tool.id==='vector.summarize_within')delete next.field;}
      for (const [field, raw] of fields) {
        if (resolveInput(schema, raw)['x-geospace-field-source'] === key) delete next[field];
      }
      return next;
    });
  }
  const supportsPublish = ['RasterResult', 'FeatureCollection'].includes(tool.output_kind);
  const recipe=replay && !validation && recipes(project.id,tool.id,values,publishLayer);
  useEffect(()=>setRecipeText(''),[values,publishLayer,validation]);
  const payload={tool_id:tool.id,implementation_id:implementation,input:discreteResample?{...values,resampling:'nearest'}:values,output_name:name,...(supportsPublish&&!publishLayer?{publish_layer:false}:{})};
  return <section ref={floatingRef} className="gs-tool" role={isDocked?'region':'dialog'} data-workspace-panel={isDocked||undefined} aria-label={toolName(tool) + '工具'} style={isDocked?undefined:{ left: position.x, top: position.y, ...(supportsBrowser(tool) ? { height: 620 } : {}) }}>
    <header {...(isDocked?{}:headerProps)}><span>{toolName(tool)}</span>{!docked&&<div className="gs-tool-header-actions">{onToggleFloat&&<button type="button" className="gs-tool-mode-btn" onClick={onToggleFloat} aria-label={dockedRight?'切换为浮动窗口':'停靠到右侧面板'} title={dockedRight?'弹出为浮动窗口':'停靠到右侧面板'}>{dockedRight?'↗':'⇥'}</button>}<button onClick={onClose} aria-label="关闭工具窗口">×</button></div>}</header>
    {tool.catalog&&<p className="gs-tool-path" aria-label="工具分类">{tool.catalog.path.join(' › ')}</p>}
    {fixedSelection && fixedSelection.count === undefined && <p role="status" className="gs-description" aria-label="本次分析的固定输入">
      固定使用 MNDWI 成果 · {frozenLayer?.name || '图层已移除'}<br/>
      成果编号 {fixedSelection.resource.id} · 版本 {fixedSelection.resource.version.replace(/^sha256:/,'').slice(0,12)}
      {values.band && <> · 波段 {values.band}{fixedBand?.name && '（'+fixedBand.name+'）'}{fixedBand?.dtype && ' · '+fixedBand.dtype}</>}
    </p>}
    {fixedSelection && fixedSelection.count !== undefined && <p role="status" className="gs-description">仅分析选中要素 · 固定快照 {fixedSelection.count} 个要素；修改地图选择不会扩大输入。</p>}
    <p className="gs-description">{toolDescription(tool)}</p>
    <fieldset className="gs-tool-fields gs-tool-parameters" disabled={busy}>
      {!replay&&!fixedSelection&&<div className="gs-file-row">
       <button type="button" onClick={()=>{localStorage.setItem(draftKey,JSON.stringify({version:tool.version,values,name,publishLayer,listDrafts,queryType}));setHasDraft(true);}}>保存参数草稿</button>
       {hasDraft&&<><button type="button" onClick={()=>{
         const draft=JSON.parse(localStorage.getItem(draftKey)||'null');
         if(!draft||draft.version!==tool.version){window.alert('工具版本已变化，请重新填写。');return;}
         setValues(draft.values);setName(draft.name);setPublishLayer(draft.publishLayer);setListDrafts(draft.listDrafts);setQueryType(draft.queryType);
       }}>恢复草稿</button><button type="button" onClick={()=>{localStorage.removeItem(draftKey);setHasDraft(false);}}>清除草稿</button></>}
      </div>}
      {replay && <div className="gs-replay">
        <strong>从历史任务重跑 · {replay.id.slice(0,8)}</strong>
        <p>新建独立任务，保留原结果。工具版本 {replay.tool_version || '未知'} → {tool.version}</p>
        {historic?.warning && <p role="status">{historic.warning}，请核对当前输入。</p>}
        {bound && <p>当前输入 {bound.name} · 版本 {bound.resource.version.slice(0,16)}</p>}
        {recipe && <details><summary>复制当前参数到 CLI / MCP</summary>
          <p>使用同一工程的 GIS 服务执行，复用当前参数，不使用缓存。</p>
          {Object.entries(recipe).map(([key,code])=><button type="button" key={key} onClick={async()=>{
            setRecipeText(code);
            try { await navigator.clipboard.writeText(code); } catch { /* allow manual copy */ }
          }}>复制 {key}</button>)}
          {recipeText && <textarea aria-label="当前分析配方" rows={4} readOnly value={recipeText} onFocus={e=>e.target.select()}/>}
        </details>}
      </div>}
      {selectedGroup && <div role="status">
        当前按全层 {selectedContent?.descriptor?.feature_count ?? selectedContent?.geojson?.features?.length} 个要素运行，已选 {selectedGroup.indices.length} 个。
        {onUseSelection && selectionInputField(tool,selectedGroup.geometryTypes) === 'source' &&
          <button type="button" onClick={() => onUseSelection(selectedGroup.layerId,tool.id)}>仅分析选中要素</button>}
      </div>}
      {engines.length > 1 && <label><span>执行引擎</span><select aria-label="执行引擎" value={implementation} onChange={e => chooseEngine(e.target.value)}>{engines.map(i => <option key={i.id} value={i.id} disabled={!i.available}>{i.label}{i.available ? '' : ' · 当前不可用'}</option>)}</select></label>}
      {rasterEngine && descriptor && <div role="status" aria-label="计算位置与引擎推荐" className="gs-engine-guidance">
        <strong>{!entries?'正在查询执行引擎…':registry?.failed?'无法获取服务引擎信息，请检查连接。':!chosenEngine && gridError && !serviceAvailable ? '当前输入没有已确认可执行的引擎' :
          (chosenEngine ? '已指定：' : '自动推荐：')+(implementation === browserContract?.id ? '当前浏览器' : engines.find(i=>i.id===implementation)?.label || implementation)}</strong>
        {entries&&<span>{descriptor.width > 0 && descriptor.height > 0 && `输入网格 ${descriptor.width} × ${descriptor.height}。`}{gridError
          ? gridError.split('，请')[0]+'。'+(serviceAvailable
            ? (implementation === browserContract?.id ? '手动选择已保留；请切换到 GIS 服务，或先裁剪输入。' : '在 GIS 服务处理原始网格，无需先裁剪。')
            : '尚未确认有可用的 GIS 服务；请先裁剪输入，或检查服务连接。')
          : (implementation === browserContract?.id ? '当前网格符合浏览器计算条件。' : '按所选服务计算；当前网格也支持浏览器。')}</span>}
        {chosenEngine && <button type="button" onClick={() => chooseEngine(undefined)}>恢复自动推荐</button>}
      </div>}
      {fields.map(([key, raw]) => {
        if(key==='resampling' && discreteResample)return <label key={key}><span>重采样方法</span>
          <select disabled aria-label="重采样方法" value="nearest"><option value="nearest">最近邻（类别数据）</option></select>
          <small>此波段是分类或质量掩膜，只使用最近邻，避免生成原数据中不存在的类别值。</small></label>;
        const node = resolveInput(schema, raw), required = schema.required?.includes(key), kind = formKind(key, node, tool.id);
        const specialized=['network.route','terrain.hydrology','statistics.spatial','raster.interpolate','raster.sample_points'].includes(tool.id);
        if(tool.id==='terrain.hydrology'&&((['outlet_row','outlet_col','radius'].includes(key)&&values.operation!=='watershed')||(key==='threshold'&&values.operation!=='streams')))return null;
        if(tool.id==='raster.interpolate'&&values.method==='tin'&&['neighbors','power'].includes(key))return null;
        const label = node['x-geospace-label'] || (specialized&&node.title&&/[^\x00-\x7F]/.test(node.title)?node.title:fieldLabel(key)) || node.title || key;
        if (key==='bands' && kind==='numbers') return <label key={key}><span>{label}</span>
          <input value={listDrafts[key]??values.bands?.join(', ')??''} placeholder="全部波段，例如 3, 2, 1" onChange={event=>{
            const draft=event.target.value;
            setListDrafts(old=>({...old,bands:draft}));
            change('bands',parseNumberList(draft,{maxItems:16,integer:true}).value);
          }}/>
          <small className="gs-muted">{rasterBands(selectedContent?.descriptor).map(band=>band.label).join(' / ') || '请选择影像'}</small>
        </label>;
        if(node['x-geospace-field-source'] || tool.id.startsWith('vector.')&&tool.id!=='vector.query'&&['field','group_field','target_field','join_field'].includes(key)){
          const slot=node['x-geospace-field-source'] || (key==='join_field'||tool.id==='vector.summarize_within'&&key==='field'?'overlay':'source');
          const reference=values[slot];
          const layer=options.find(layer=>layer.resource.kind===reference?.kind&&layer.resource.id===reference?.id);
          const content=layer?contents[layer.id]:undefined;
          const numeric=node['x-geospace-numeric-field'] || key==='field'&&['vector.summary','vector.summarize_within'].includes(tool.id);
          const choices=(content?.descriptor?.fields||[]).filter((field:any)=>!numeric||['number','mixed','null'].includes(field.type));
          return <label key={key}><span>{label}{required?' *':''}</span><select value={values[key]===undefined?'':'field:'+values[key]} onChange={e=>change(key,e.target.value===''?undefined:e.target.value.slice(6))}><option value="">{required?'选择字段':tool.id==='network.route'?(key==='speed_field'?'使用默认速度':'按双向通行'):'不分组 / 不汇总字段'}</option>{choices.map((field:any)=><option key={field.name} value={'field:'+field.name}>{field.name||'（空字段名）'} · {field.type}</option>)}</select></label>;
        }
        if(kind==='numbers')return <label key={key}><span>{label}{required?' *':''}</span><input value={listDrafts[key]??values[key]?.join(', ')??''} placeholder={key==='distances'?'100, 500, 1000':key==='breaks'?'0, 0.2, 0.5, 1':key==='new_values'?'1, 2, 3':'逗号分隔的数值'} onChange={e=>{const draft=e.target.value;setListDrafts(old=>({...old,[key]:draft}));change(key,parseNumberList(draft,{maxItems:node.maxItems??1000,integer:node.items?.type==='integer'}).value);}}/>{key==='breaks'&&<small className="gs-muted">区间左闭右开，最后一个区间包含上限；每段对应一个新值。</small>}</label>;
        if(key==='expression')return <label key={key}><span>{label} *</span><textarea value={values[key]??''} spellCheck={false} placeholder="例如 (B2-B1)/(B2+B1) 或 where(B1>0, B1, 0)" onChange={e=>change(key,e.target.value)}/><small className="gs-muted">B1、B2 代表输入影像的波段；参与计算的波段共用有效像元掩膜。</small></label>;
        if (tool.id === 'vector.query' && key === 'field') return <label key={key}><span>{label}</span><select value={values.field === undefined ? '' : 'field:' + values.field} onChange={e => {
          const field = e.target.value === '' ? undefined : e.target.value.slice(6), type = queryFields.find((item: any) => item.name === field)?.type;
          setQueryType(Object.hasOwn(scalarLabels, type) ? type : 'string');
          setValues(v => { const next = queryFieldValues(v, field); if (type === 'null') next.value = null; return next; });
        }}><option value="">不筛选属性</option>{queryFields.map((field: any) => <option key={field.name} value={'field:' + field.name}>{field.name || '（空字符串字段名）'} / {scalarLabels[field.type] || '混合类型'}</option>)}</select></label>;
        if (tool.id === 'vector.query' && ['operator', 'value'].includes(key) && values.field === undefined) return null;
        if (kind === 'query-value') return <React.Fragment key={key}>{queryField?.type === 'mixed' && <label><span>比较值类型</span><select value={queryType} onChange={e => { setQueryType(e.target.value); change('value', e.target.value === 'null' ? null : undefined); }}>{Object.entries(scalarLabels).map(([type, text]) => <option key={type} value={type}>{text}</option>)}</select></label>}<label><span>{label}（{scalarLabels[queryType]}）</span>{queryType === 'boolean' ? <select value={values.value === undefined ? '' : String(values.value)} onChange={e => change(key, parseScalar(e.target.value, queryType))}><option value="">选择布尔值</option><option value="true">真（true）</option><option value="false">假（false）</option></select> : <input type={queryType === 'number' ? 'number' : 'text'} step="any" disabled={queryType === 'null'} value={queryType === 'null' ? 'null' : values.value ?? ''} onChange={e => change(key, parseScalar(e.target.value, queryType), queryType === 'string')} />}</label></React.Fragment>;
        if (kind === 'bbox') return <fieldset key={key} style={{ border: '1px solid var(--gs-line)', margin: '11px 0', padding: '8px' }}><legend>{label}{required ? ' *' : ''}</legend>{!required && <label><input type="checkbox" checked={values[key] !== undefined} onChange={e => change(key, e.target.checked ? bounds ? [...bounds] : ['', '', '', ''] : undefined)} />启用范围筛选</label>}{(required || values[key] !== undefined) && <div className="gs-bbox-grid">{['西（经度）', '南（纬度）', '东（经度）', '北（纬度）'].map((direction, index) => <label key={direction}><span>{direction}</span><input style={{ width: '100%' }} type="number" step="any" value={values[key]?.[index] ?? ''} onChange={e => { const extent = [...(values[key] || ['', '', '', ''])]; extent[index] = e.target.value === '' ? '' : Number(e.target.value); change(key, extent); }} /></label>)}</div>}</fieldset>;
        if (kind === 'integers') return <label key={key}><span>{label}{required ? ' *' : ''}</span><input value={listDrafts[key] ?? values[key]?.join(', ') ?? ''} placeholder="4, 5, 6（逗号分隔）" onChange={e => { const draft = e.target.value; setListDrafts(v => ({ ...v, [key]: draft })); const parsed = parseIntegerList(draft, node.maxItems); change(key, parsed.value); }} /></label>;
        if (kind === 'unsupported') return <div key={key} className="gs-muted">{label}：{required ? '此必填参数面板待完善，请通过 GIS 助手调用' : '使用默认设置'}</div>;
        if (key === 'elevation_unit') return <React.Fragment key={key}><label><span>{label} *</span><select value={values[key] ?? ''} onChange={e => change(key, e.target.value || undefined)}><option value="">请选择高程单位</option>{node.enum.map((value: string) => <option key={value} value={value}>{optionLabels[value] || value}</option>)}</select></label><div className="gs-muted">源波段声明单位：{selectedContent?.descriptor?.bands?.find((band: any) => band.index === (values.band || 1))?.unit || '未声明，请核对数据来源'}</div></React.Fragment>;
        const reference = kind === 'reference';
        const choices = reference ? compatible(node, key) : key === 'dataset_id' ? options.filter(l => l.resource.kind === 'dataset') : [];
        return <label key={key}><span>{label}{required ? ' *' : ''}</span>{reference || key === 'dataset_id' ? <select disabled={key===fixedSelection?.field} aria-label={key===fixedSelection?.field?(fixedSelection?.count === undefined ? '固定 MNDWI 输入' : '选中要素输入快照'):undefined} value={key === 'dataset_id' ? values[key] || '' : values[key]?.id || ''} onChange={e => { const layer = choices.find(l => l.resource.id === e.target.value); change(key, layer ? key === 'dataset_id' ? layer.resource.id : { kind: layer.resource.kind, id: layer.resource.id } : undefined); }}><option value="">选择图层</option>{choices.map(l => <option key={l.id} value={l.resource.id}>{l.name}</option>)}</select> : node.enum ? <select value={values[key] ?? ''} onChange={e => change(key, e.target.value === '' ? undefined : node.type === 'number' || node.type === 'integer' ? Number(e.target.value) : e.target.value)}><option value="">{required ? '请选择' : '默认'}</option>{node.enum.map((v: any) => <option key={String(v)} value={v}>{optionLabel(key, v)}</option>)}</select> : node.type === 'boolean' ? <input type="checkbox" checked={Boolean(values[key])} onChange={e => change(key, e.target.checked)} /> : <input type={node.type === 'string' ? (node.format === 'date' ? 'date' : 'text') : 'number'} placeholder={node.type === 'string' && node.format === 'date' ? 'YYYY-MM-DD' : undefined} value={values[key] ?? ''} min={node.minimum ?? node.exclusiveMinimum} max={node.maximum ?? node.exclusiveMaximum} step={node.type === 'integer' ? 1 : 'any'} onChange={e => change(key, e.target.value === '' ? undefined : node.type === 'string' ? e.target.value : Number(e.target.value))} />}{node.description&&<small className="gs-muted">{node.description}</small>}</label>;
      })}
      <label><span>结果名称</span><input value={name} onChange={e => setName(e.target.value)} /></label>
      {supportsPublish && <label className="gs-tool-publish-toggle"><span>结果加入地图图层</span><input type="checkbox" checked={publishLayer} onChange={e => setPublishLayer(e.target.checked)} /></label>}
    </fieldset>
    {validation && <p className="gs-error" role="status">{String(validation).replace(/^([a-z_]+)：/, (_, key) => (fieldLabel(key) || key) + '：')}</p>}
    {implementation === contractFor(tool)?.id ? <BrowserAnalysis tool={tool} input={values} project={project} contents={contents} name={name} validation={validation || ''} onBusy={setBrowserBusy} onAccepted={onAccepted}/> :
      <TaskSubmissionFooter submission={submission} payload={payload} disabled={Boolean(validation)} onViewTask={onViewTask} hint="计算结果将保存为工程图层或产物"/>}
  </section>;
}

export function ToolDialog(props: React.ComponentProps<typeof StandardToolDialog>) {
  if(props.tool.input_schema?.['x-geospace-panel']==='raster')
    return <ExternalRasterPanel key={props.project.id+props.tool.id} {...props}/>;
  if(['raster.normalize','raster.weighted_mean'].includes(props.tool.id))return <RasterEvaluationDialog {...props}/>;
  if(['raster.kernel_density','raster.road_cost','raster.cost_distance'].includes(props.tool.id))return <DensityCostDialog {...props}/>;
  if(['raster.align','raster.calculator'].includes(props.tool.id))return <RasterAlgebraDialog {...props}/>;
  return ['map.thematic', 'map.raster'].includes(props.tool.id) ? <CartographyDialog {...props} /> : <StandardToolDialog {...props} />;
}
