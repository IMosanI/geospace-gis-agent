import {useTaskSubmission} from './useTaskSubmission.ts';
import {TaskSubmissionFooter} from './TaskSubmissionFooter.tsx';
import {useDockedPanel} from './WorkspaceViews';
import { useFloatingWindow } from "./useFloatingWindow";
import React, { useEffect, useId, useRef, useState } from 'react';
import type { Content, Project, Tool, Task } from './api';
import { api, toolDescription, toolName } from './api';
import { cartographyGroup, cartographyKind, cartographyRevision, cartographySourceValues, initialScalarValue, parseCategoryLabels, parseNumberList, preferredLayer, resolveInput, validateCartographyForm } from './toolForm.mjs';

const labels: Record<string, string> = {
  layout_style: '制图主题', class_min: '统一分级下限', category_colors: '固定类别配色', source: '制图数据', title: '地图标题', subtitle: '副标题', source_label: '来源 / 作者 / 日期', field: '专题字段', scheme: '分级方法', classes: '类别数', breaks: '手动分界值',
  cmap: '配色', symbol: '符号方式', band: '显示波段', rgb: 'RGB 合成', categorical: '类别栅格', category_labels: '类别图例标签', stretch: '拉伸方式', stretch_pct: '拉伸百分位',
  legend_columns:'图例列数（0 自动）', editable_svg:'SVG 保留可编辑文字',axis_labels:'显示坐标刻度',preset: '版式预设', fmt: '输出格式', dpi: '分辨率（DPI）', figsize: '自定义尺寸（英寸）', output: '下载文件名', legend: '显示图例', scalebar: '显示比例尺', north_arrow: '显示指北针', graticule: '显示经纬网',
  projection: '地图投影', extent: '显示范围（WGS84）', basemap: '背景地理要素', overlays: '叠加矢量图层', hillshade: '叠加山体阴影', hillshade_alpha: '阴影透明度',
  legend_title: '图例标题', legend_loc: '图例位置', scalebar_position: '比例尺位置', scalebar_units: '比例尺单位', north_arrow_position: '指北针位置', font_scale: '字体倍率',
  background: '画布背景色', opacity: '主图层透明度', normalize_by: '数值归一化', size_field: '符号大小字段', size_min: '最小符号面积', size_max: '最大符号面积',
  edge_color: '边界颜色', edge_width: '边界线宽', missing_color: '缺失值颜色', label_field: '要素标注字段', method: '旧版分级参数', vmin: '显示数值下限', vmax: '显示数值上限', gamma: '伽马系数', nodata: '额外无效值',
};
const optionLabels: Record<string, string> = {
  standard: '标准', publication: '论文 · 白底黑框', auto: '自动', quantile: '分位数（各类数量接近）', equal: '等间隔', natural_breaks: '自然断点', fisher_jenks: 'Fisher–Jenks 自然断点', std_mean: '均值与标准差', percentiles: '百分位', headtail: '头尾分级', boxplot: '箱线分级', geometric: '几何间隔', pretty: '易读间隔', manual: '手动分界', categorical: '按类别',
  choropleth: '分级设色', proportional: '比例符号', graduated: '分级符号', percent: '百分位拉伸', minmax: '最小 / 最大值', stddev: '标准差拉伸', none: '不拉伸',
  web: '屏幕 / 网页', print: '横向打印', a4_portrait: 'A4 纵向', poster: '海报', slide: '演示文稿', square: '方形', thumbnail: '缩略图',
  lower_left: '左下', lower_right: '右下', upper_left: '左上', upper_right: '右上', 'lower left': '左下', 'lower right': '右下', 'upper left': '左上', 'upper right': '右上', 'outside right': '图外右侧', 'outside left': '图外左侧', 'outside bottom': '图外下方',
  coastline: '海岸线', borders: '国界', land: '陆地', ocean: '海洋', lakes: '湖泊', rivers: '河流', km: '千米', m: '米', mi: '英里', png: 'PNG 图像', svg: 'SVG 矢量图', pdf: 'PDF 文档', jpg: 'JPEG 图像', tiff:'TIFF 无损印刷',
};
const descriptions: Record<string, string> = {
  layout_style: '论文主题使用白纸黑框、重叠标注避让和版面截断预检；背景色仅在标准主题生效。', class_min: '与手动分界值配合固定跨期分级范围；即使某一类为空也保留图例和颜色。', category_colors: '每行填写“类别=十六进制颜色”，例如 0=#ecebe5；1=#2476ab。未出现的类别保留在图例，出现未声明类别则拒绝出图。',
  field: '不选择字段时使用单色；文字字段请选择“按类别”。', breaks: '用逗号分隔，例如 0, 10.5, 25；手动分级时须严格递增。',
  rgb: '依次选择红、绿、蓝通道的实际波段编号；启用后使用 RGB 合成。', stretch_pct: '下限和上限百分位，范围为 0–100。', categorical: '适用于类别编号；不能同时使用 RGB、伽马调整或连续数值范围。', category_labels: '每行填写“数值=标签”（例如 0=持续非水体）；留空时自动读取上游报告类别名。',
  cmap: '可使用 Matplotlib 配色名称；保持默认即可开始制图。', figsize: '宽和高以英寸计；留用预设时无需填写。画布总像素最多 2000 万。', output: '可留空自动命名；仅填写文件名，扩展名须匹配输出格式。',
  projection: '自动投影适用于常见区域；也可输入 albers、lambert、utm、mercator、platecarree 等名称或 epsg:代码。', extent: '会实际裁切显示范围。西 < 东，南 < 北；暂不支持跨度超过 180° 的范围。',
  basemap: '离线 Natural Earth 1:110m 背景，仅供地理定位，不适合局部边界分析。', overlays: '按选择顺序叠加，最多 4 层。可调整符号颜色或隐藏参考层图例。', hillshade: '可选单波段山体阴影栅格，服务会重投影对齐。',
  normalize_by: '按地理面积（平方公里）或数值字段作除数；需先选择专题字段，类别分级不支持归一化。', size_field: '比例 / 分级符号的数值字段。', size_min: '符号面积以平方点计。', method: '兼容旧调用参数；填写后会覆盖“分级方法”，通常留空。',
  symbol: '自动方式按数据选择符号；大小字段和符号面积可在高级设置中调整。',
  nodata: '额外屏蔽这个原始像元值，在比例系数和偏移量校准前匹配；原始栅格的无效值掩膜仍保留。', vmin: '下限与上限须成对填写，且下限小于上限。', source_label: '此文本加入地图页脚；数据来源信息仍会自动记录。',
};
const tupleLabels: Record<string, string[]> = { rgb: ['红通道', '绿通道', '蓝通道'], stretch_pct: ['下限（%）', '上限（%）'], figsize: ['宽（英寸）', '高（英寸）'], extent: ['西（经度）', '南（纬度）', '东（经度）', '北（纬度）'] };
const groups = [{ id: 'basic', title: '基本信息', open: true }, { id: 'theme', title: '专题分级 / 栅格显示', open: true }, { id: 'layout', title: '版式输出', open: false }, { id: 'advanced', title: '高级设置', open: false }];
type Props = { tool: Tool; project: Project; contents: Record<string, Content>; offset: number; initialLayerId?: string; revisionTask?: Task; defaultImplementation?: string; dockedRight?: boolean; onToggleFloat?: () => void; onClose: () => void; onAccepted: (task: {id:string}) => void; onViewTask?:(id:string)=>void };

export function CartographyDialog({ tool, project, contents, offset, initialLayerId, revisionTask, defaultImplementation = 'python', dockedRight, onToggleFloat, onClose, onAccepted, onViewTask }: Props) {
 const docked=useDockedPanel();
 const isDocked=docked||Boolean(dockedRight);
  const floatingRef=useRef<HTMLElement>(null), headerProps=useFloatingWindow(floatingRef, Boolean(dockedRight));
  const schema = tool.input_schema, id = useId();
  const [values, setValues] = useState<Record<string, any>>({}), [drafts, setDrafts] = useState<Record<string, string>>({}), [name, setName] = useState(toolName(tool) + '结果');
  const submission=useTaskSubmission(project.id,onAccepted);
  const busy=submission.busy||!!submission.receipt;
  const [implementation, setImplementation] = useState(defaultImplementation), [implementations, setImplementations] = useState<any[]>([]);
  const [position] = useState({ x: 12 + offset * 16, y: 52 + offset * 16 });
  const fields = Object.entries(schema.properties || {});
  function layersFor(key: string) {
    let node = resolveInput(schema, schema.properties[key]);
    if (key === 'overlays') node = resolveInput(schema, node.items);
    const kinds = node.properties?.kind?.enum || [node.properties?.kind?.const], raster = kinds.includes('raster');
    return project.layers.filter(layer => kinds.includes(layer.resource.kind) && (contents[layer.id]?.kind || (layer.resource.kind === 'raster' ? 'raster' : 'vector')) === (raster ? 'raster' : 'vector'));
  }
  const references = Object.fromEntries(['source', 'hillshade', 'overlays'].filter(key => schema.properties[key]).map(key => [key, layersFor(key).map(layer => ({ kind: layer.resource.kind, id: layer.resource.id }))]));
  const sourceLayer = project.layers.find(layer => layer.resource.kind === values.source?.kind && layer.resource.id === values.source?.id), content = sourceLayer ? contents[sourceLayer.id] : undefined;
  const sourceFields = content?.descriptor?.fields || [], bandCount = content?.descriptor?.count;
  useEffect(() => {
    const initial: Record<string, any> = {};
    for (const [key, raw] of fields) {
      const node = resolveInput(schema, raw), value = initialScalarValue(key, raw, node, schema.required?.includes(key));
      if (value !== undefined) initial[key] = structuredClone(value);
    }
    if(tool.id==='map.raster'&&!initial.categorical)delete initial.categorical;
    const revision=cartographyRevision(revisionTask,project.id,tool.id,schema);
    if (revision) {setValues({...initial,...revision.values});setDrafts({});setName(revision.name);setImplementation(revision.implementation);return;}
    if(schema.properties.layout_style) Object.assign(initial,{layout_style:'publication',preset:'print',figsize:[180/25.4,130/25.4],dpi:300,fmt:'pdf',background:'#ffffff'});
    const layer = preferredLayer(layersFor('source'), initialLayerId);
    if (layer) initial.source = {...layer.resource};
    setValues(initial); setDrafts({});
  }, [tool.id]);
  const classified=tool.id==='map.raster'&&['classification','mask'].includes(content?.descriptor?.role);
  useEffect(()=>{
    if(classified) setValues(previous=>({...previous,categorical:true,rgb:undefined,vmin:undefined,vmax:undefined,gamma:1}));
  },[classified,sourceLayer?.id]);
  useEffect(() => { if (!revisionTask) setImplementation(defaultImplementation); }, [defaultImplementation]);
  useEffect(() => { const abort = new AbortController(); api('GET', '/v1/implementations', undefined, abort.signal).then(reply => setImplementations(reply.implementations.filter((item: any) => item.tool_id === tool.id))).catch(() => {}); return () => abort.abort(); }, [tool.id]);
  const draftError = Object.entries(drafts).map(([key, draft]) => ['category_labels','category_colors'].includes(key) ? parseCategoryLabels(draft,key==='category_colors').error : parseNumberList(draft, { maxItems: resolveInput(schema, schema.properties[key]).maxItems }).error).find(Boolean);
  const validation = draftError || validateCartographyForm(schema, values, tool.id, sourceFields, references, bandCount);
  function change(key: string, value: any) { setValues(prior => { const next = { ...prior }; if (value === undefined) delete next[key]; else next[key] = value; return next; }); }
  function renderField(key: string, raw: any) {
    const node = resolveInput(schema, raw), kind = cartographyKind(key, node), label = labels[key] || node.title || key, controlId = id + '-' + key, required = schema.required?.includes(key);
    const help = descriptions[key] && <p className="gs-map-help">{descriptions[key]}</p>;
    if (kind === 'unsupported') return <p className="gs-error" key={key}>{label}：面板尚不支持此参数，无法提交。</p>;
    if (kind === 'category_labels' || kind === 'category_colors') {
      const formatted = values[key] && typeof values[key] === 'object' ? Object.entries(values[key]).map(([k, v]) => `${k}=${v}`).join('\n') : '';
      return <div className="gs-map-field" key={key}><label htmlFor={controlId}><span>{label}</span><textarea id={controlId} rows={3} disabled={busy || !values.categorical && key==='category_labels'} placeholder={key==='category_colors'?'0=#ecebe5\n1=#2476ab':'0=持续非水体\n1=水域萎缩\n2=水域扩张\n3=稳定水体'} value={drafts[key] ?? formatted} onChange={event => { const draft = event.target.value; setDrafts(prior => ({ ...prior, [key]: draft })); change(key, parseCategoryLabels(draft,key==='category_colors').value); }} /></label>{help}</div>;
    }
    if (kind === 'reference') {
      const options = layersFor(key), selected = values[key] ? values[key].kind + ':' + values[key].id : '';
      return <div className="gs-map-field" key={key}><label htmlFor={controlId}><span>{label}{required ? ' *' : ''}</span><select id={controlId} value={selected} disabled={busy} onChange={event => {
        const layer = options.find(item => item.resource.kind + ':' + item.resource.id === event.target.value), reference = layer ? {...layer.resource} : undefined;
        if (key === 'source') {
          setDrafts(prior=>Object.fromEntries(Object.entries(prior).filter(([k])=>['extent','figsize'].includes(k))));
          setValues(prior=>({...cartographySourceValues(prior,reference),...(tool.id==='map.raster'?{band:1,gamma:1,stretch:'percent'}:{scheme:'quantile',symbol:'auto'})}));
        } else change(key, reference);
      }}><option value="">{required ? '选择工程图层' : '不叠加'}</option>{selected && !options.some(layer => layer.resource.kind + ':' + layer.resource.id === selected) && <option value={selected}>图层已失效，请重新选择</option>}{options.map(layer => <option key={layer.id} value={layer.resource.kind + ':' + layer.resource.id}>{layer.name}</option>)}</select></label>{help}</div>;
    }
    if (kind === 'field') {
      const selected = values[key] === undefined || values[key] === null ? '' : key === 'normalize_by' && values[key] === 'area' ? 'area' : 'field:' + values[key];
      const choices = sourceFields.filter((field: any) => !(key === 'normalize_by' && field.name === 'area'));
      return <div className="gs-map-field" key={key}><label htmlFor={controlId}><span>{label}</span><select id={controlId} value={selected} disabled={busy} onChange={event => change(key, event.target.value === '' ? undefined : event.target.value === 'area' ? 'area' : event.target.value.slice(6))}><option value="">{key === 'field' ? '单色（不使用字段）' : '不使用'}</option>{key === 'normalize_by' && <option value="area">按面积（平方公里）</option>}{selected.startsWith('field:') && !choices.some((field: any) => field.name === values[key]) && <option value={selected}>原字段已失效，请重新选择</option>}{choices.map((field: any) => <option key={field.name} value={'field:' + field.name}>{field.name === '' ? '（空字符串字段名）' : field.name} · {({ number: '数值', string: '文字', boolean: '布尔', mixed: '混合', null: '空值' } as any)[field.type] || field.type}</option>)}</select></label>{help}</div>;
    }
    if (kind === 'numbers' && key !== 'breaks') {
      const optional = raw.anyOf?.some((item: any) => item.type === 'null'), enabled = values[key] !== undefined && values[key] !== null;
      return <fieldset className="gs-map-tuple" key={key}><legend>{label}</legend>{optional && <label className="gs-map-toggle"><input type="checkbox" checked={enabled} disabled={busy} onChange={event => change(key, event.target.checked ? key === 'extent' && (content?.bounds || content?.descriptor?.bbox) ? [...(content?.bounds || content?.descriptor?.bbox)] : Array.from({ length: node.minItems }, () => '') : undefined)} />启用{label}</label>}{(!optional || enabled) && <div className="gs-map-tuple-inputs">{tupleLabels[key].map((text, index) => <label key={text}><span>{text}</span><input type="number" step={key === 'rgb' ? 1 : 'any'} disabled={busy} value={values[key]?.[index] ?? ''} onChange={event => { const next = [...(values[key] || Array.from({ length: node.minItems }, () => ''))]; next[index] = event.target.value === '' ? '' : Number(event.target.value); change(key, next); }} /></label>)}</div>}{help}</fieldset>;
    }
    if (kind === 'numbers') return <div className="gs-map-field" key={key}><label htmlFor={controlId}><span>{label}</span><input id={controlId} disabled={busy} value={drafts[key] ?? values[key]?.join(', ') ?? ''} placeholder="例如 0, 10.5, 25" onChange={event => { const draft = event.target.value; setDrafts(prior => ({ ...prior, [key]: draft })); change(key, parseNumberList(draft, { maxItems: node.maxItems }).value); }} /></label>{help}</div>;
    if (kind === 'basemap') return <fieldset className="gs-map-checks" key={key}><legend>{label}</legend>{node.items.enum.map((item: string) => <label key={item}><input type="checkbox" disabled={busy} checked={(values[key] || []).includes(item)} onChange={event => change(key, event.target.checked ? [...(values[key] || []), item] : (values[key] || []).filter((value: string) => value !== item))} />{optionLabels[item] || item}</label>)}{help}</fieldset>;
    if (kind === 'overlays') {
      const selected = values[key] || [], options = layersFor(key);
      return <fieldset className="gs-map-overlays" key={key}><legend>{label}（{selected.length}/4）</legend>{selected.map((reference: any) => <div key={reference.kind + ':' + reference.id}><span>{options.find(layer => layer.resource.kind === reference.kind && layer.resource.id === reference.id)?.name || '已失效图层'}</span>
        <label><input type="checkbox" disabled={busy} checked={reference.show_legend!==false} onChange={e=>change(key,selected.map((r:any)=>r===reference?{...r,show_legend:e.target.checked}:r))}/>图例</label>
        <input aria-label="叠加符号颜色" type="color" disabled={busy} value={reference.color||['#146b98','#aa4826','#485663','#6a488d'][selected.indexOf(reference)]} onChange={e=>change(key,selected.map((r:any)=>r===reference?{...r,color:e.target.value}:r))}/>
        <button disabled={busy} onClick={() => change(key, selected.filter((item: any) => item.kind !== reference.kind || item.id !== reference.id))}>移除</button></div>)}{options.map(layer => { const checked = selected.some((item: any) => item.kind === layer.resource.kind && item.id === layer.resource.id); return <label key={layer.id}><input type="checkbox" checked={checked} disabled={busy || !checked && selected.length >= (node.maxItems || 4)} onChange={event => change(key, event.target.checked ? [...selected, { ...layer.resource, label:layer.name.slice(0,80) }] : selected.filter((item: any) => item.kind !== layer.resource.kind || item.id !== layer.resource.id))} />{layer.name}</label>; })}{!options.length && <p className="gs-map-help">工程中暂无可叠加的矢量图层。</p>}{help}</fieldset>;
    }
    const control = node.enum ? <select id={controlId} disabled={busy} value={values[key] ?? ''} onChange={event => change(key, event.target.value === '' ? undefined : event.target.value)}><option value="">{key === 'method' ? '不覆盖分级方法' : '使用默认值'}</option>{node.enum.map((value: any) => <option key={String(value)} value={value}>{optionLabels[value] || value}</option>)}</select> : kind === 'boolean' ? <input id={controlId} type="checkbox" disabled={busy||classified&&key==='categorical'} checked={Boolean(values[key])} onChange={event => change(key, event.target.checked)} /> : <input id={controlId} disabled={busy} type={['background', 'edge_color', 'missing_color'].includes(key) ? 'color' : kind === 'string' ? 'text' : 'number'} step={kind === 'integer' ? 1 : 'any'} min={node.minimum ?? node.exclusiveMinimum} max={node.maximum ?? node.exclusiveMaximum} maxLength={node.maxLength} value={values[key] ?? ''} onChange={event => change(key, kind === 'string' ? event.target.value : event.target.value === '' ? undefined : Number(event.target.value))} />;
    return <div className="gs-map-field" key={key}><label htmlFor={controlId}><span>{label}{required ? ' *' : ''}</span>{control}</label>{help}</div>;
  }
  function indexPreset(delta:boolean){
    journal(85,88);
    setValues(prior=>({...prior,cmap:delta?'BrBG':'YlGn',vmin:delta?-1:0,vmax:1,gamma:1,stretch:'none',
      legend_title:delta?'ΔRSEI':'RSEI',legend_loc:'outside bottom'}));
    setDrafts(prior=>{const next={...prior};delete next.figsize;return next});
  }
  function paperPreset(){setValues(prior=>({...prior,layout_style:'publication',preset:'print',dpi:300,figsize:undefined,background:'#ffffff'}));}
  function journal(width:number,height:number,clean=false){
    setValues(prior=>({...prior,layout_style:'publication',preset:'print',dpi:300,
      figsize:[width/25.4,height/25.4],background:'#ffffff',legend_loc:width<120?'outside bottom':'outside right',
      fmt:'pdf',output:undefined,font_scale:1,scalebar_position:'auto',north_arrow_position:'auto',
      ...(clean?{title:'',subtitle:'',source_label:''}:{})}));
  }
  const payload={tool_id:tool.id,implementation_id:implementation,input:values,output_name:name.trim()};
  return <section ref={floatingRef} className="gs-tool gs-cartography" role={isDocked?'region':'dialog'} data-workspace-panel={isDocked||undefined} aria-label={toolName(tool) + '工具'} style={isDocked?undefined:{ left: position.x, top: position.y }}>
    <header {...(isDocked?{}:headerProps)}><span>{toolName(tool)}</span>{!docked&&<div className="gs-tool-header-actions">{onToggleFloat&&<button type="button" className="gs-tool-mode-btn" onClick={onToggleFloat} aria-label={dockedRight?'切换为浮动窗口':'停靠到右侧面板'} title={dockedRight?'弹出为浮动窗口':'停靠到右侧面板'}>{dockedRight?'↗':'⇥'}</button>}<button onClick={onClose} aria-label="关闭制图窗口">×</button></div>}</header>
    <p className="gs-description">{toolDescription(tool)}</p>
    {classified&&<small>已识别分类数据 · 最近邻重采样与离散图例</small>}
    {tool.id==='map.raster'&&content?.descriptor?.role==='generic'&&<small>未声明类别语义。若像元为地类或掩膜编码，请勾选「类别栅格」。</small>}<div className="gs-tool-fields">
      {implementations.length > 1 && <label><span>执行引擎</span><select value={implementation} disabled={busy} onChange={event => setImplementation(event.target.value)}>{implementations.map(item => <option key={item.id} value={item.id} disabled={!item.available}>{item.id === 'python' ? 'Python GIS' : 'QGIS Processing'}{item.available ? '' : ' · 当前不可用'}</option>)}</select></label>}
      {schema.properties.layout_style&&<div className="gs-map-field"><button type="button" disabled={busy} onClick={paperPreset}>应用论文制图预设（A4 横向 · 300 DPI）</button><p className="gs-map-help">论文模式将图例、比例尺和指北针放在图框外。组合子图预设会清空标题和来源，便于在整页统一标注。</p>
        <div className="gs-studio-row">
          <small>{(values.figsize||[]).map((n:number)=>(n*25.4).toFixed(1)).join(' × ')} {values.figsize?'mm · ':''}{values.dpi||'预设'} DPI</small>
          <button disabled={busy} onClick={()=>journal(85,88)}>单栏 85 mm</button>
          <button disabled={busy} onClick={()=>journal(180,130)}>双栏 180 mm</button>
          <button disabled={busy} onClick={()=>journal(85,80,true)}>组合子图</button>
        </div>
        {tool.id==='map.raster'&&<>
         <div className="gs-studio-row">
          <button disabled={busy||!!values.categorical||!!values.rgb} onClick={()=>indexPreset(false)}>RSEI 多期 · 0 至 1</button>
          <button disabled={busy||!!values.categorical||!!values.rgb} onClick={()=>indexPreset(true)}>ΔRSEI · 零中心</button>
         </div>
         <p className="gs-map-help">适用于已归一化指数及其差值。多期保持同一范围和投影，差值色限默认 ±1，可按研究方案对称缩窄。越界值显示为端点色。</p>
         {values.cmap==='BrBG'&&(values.vmin!==-values.vmax||values.gamma!==1)&&<p role="status">当前色带中点未对准零值。请使用对称上下限和伽马 1。</p>}
        </>}
        {schema.properties.cmap&&<label>科研配色<select disabled={busy||!!values.category_colors||!!values.rgb} value={values.cmap||''} onChange={e=>change('cmap',e.target.value)}>
          <option value="" disabled>选择色带</option>
          {Object.entries({Blues:'水文蓝',YlGn:'植被绿',cividis:'色觉友好',viridis:'连续渐变',BrBG:'褐绿发散',RdBu_r:'冷暖发散',Greys:'黑白印刷',tab10:'离散分类',YlOrRd:'黄橙红'}).map(([key,text])=><option key={key} value={key}>{text} · {key}</option>)}
        </select></label>}</div>}{revisionTask&&<p className="gs-map-help">正在编辑历史参数副本，生成后作为新成果保存。</p>}{groups.map(group => <details className="gs-map-group" key={group.id} open={group.open}><summary>{group.id === 'theme' ? (tool.id === 'map.raster' ? '栅格显示' : '专题分级') : group.title}</summary>{group.id === 'basic' && <div className="gs-map-field"><label><span>工程中的结果名称</span><input value={name} maxLength={200} disabled={busy} onChange={event => setName(event.target.value)} /></label></div>}{fields.filter(([key]) => cartographyGroup(key) === group.id).map(([key, raw]) => renderField(key, raw))}</details>)}
    </div>{validation && <p className="gs-error" role="status">{String(validation).replace(/^([a-z_]+)：/, (_, key) => (labels[key] || key) + '：')}</p>}<TaskSubmissionFooter submission={submission} payload={payload} disabled={Boolean(validation)} onViewTask={onViewTask} hint="地图保存为产物，可下载所选格式" action="生成地图"/>
  </section>;
}
