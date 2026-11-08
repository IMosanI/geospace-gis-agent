import { useFloatingWindow } from "./useFloatingWindow";
import React, { useEffect, useRef, useState } from 'react';
import type { Content, Project, Tool } from './api';
import { api, toolName, toolDescription } from './api';
import { CartographyDialog } from './CartographyDialog';
import { BrowserAnalysis } from './BrowserAnalysis';
import { contractFor, engineOptions, supportsBrowser } from '../processing/contract.mjs';
import { rasterParameterError, browserRasterSourceError } from '../processing/raster-job.mjs';
import { formKind, initialScalarValue, parseIntegerList, parseScalar, preferredLayer, queryFieldValues, resolveInput, validateForm } from './toolForm.mjs';

const labels: Record<string, string> = {
  tolerance_degrees: '简化容差（度）', source: '输入图层', target: '目标图层', left: '输入图层', right: '裁剪区域', mask: '裁剪区域', distance: '缓冲距离', unit: '单位', dissolve: '融合相邻缓冲区',
  band: '波段', band_a: '第一波段', band_b: '第二波段', index: '指数类型', red_band: '红光波段', nir_band: '近红外波段', quality_band: '质量波段', quality_values: '有效质量类别',
  red_scale: '红光比例系数', red_offset: '红光偏移量', nir_scale: '近红外比例系数', nir_offset: '近红外偏移量', threshold: '阈值', minimum: '最小值', maximum: '最大值',
  value: '比较值', field: '属性字段', bbox: '地理范围（WGS84）', title: '地图标题', color: '颜色', operator: '比较方式', min_area: '最小面积', regions: '区域图层',
  reference: '参考基准', sign: '方向约定', positive_direction: '正值方向', quantity: '形变量类型', dataset_id: '输入数据', target_crs: '目标坐标系', max_features: '最大要素数',
  absolute_threshold_mm: '形变绝对阈值（毫米）', max_regions: '最大区域数', elevation_unit: '高程单位', z_factor: '高程放大系数', azimuth: '光照方位角（度）', altitude: '光照高度角（度）',
  multidirectional: '多方向光照', flat_slope_deg: '平坦坡度阈值（度）', negative_reflectance: '负反射率处理',
};
const optionLabels: Record<string, string> = { m: '米', km: '千米', mm: '毫米', cm: '厘米', ft: '英尺', 'us-ft': '美国测量英尺', degree: '度', percent: '百分比', eq: '等于', gt: '大于', lt: '小于', gte: '大于等于', lte: '小于等于', contains: '包含', intersects: '相交', toward: '朝向传感器', away: '远离传感器', velocity: '形变速率', displacement: '累计形变', 'mm/year': '毫米/年', 'm/year': '米/年', mask: '屏蔽负反射率像元', allow_clipped: '允许负值并裁切指数至 [-1, 1]' };
const spectralLabels: Record<string, string[]> = { NDVI: ['A：近红外波段', 'B：红光波段'], NDWI: ['A：绿光波段', 'B：近红外波段'], NDBI: ['A：短波红外波段', 'B：近红外波段'] };
const scalarLabels: Record<string, string> = { string: '字符串', number: '数值', boolean: '布尔值', null: '空值' };

function StandardToolDialog({ tool, project, contents, offset, onClose, onAccepted, initialLayerId, defaultImplementation }: { tool: Tool; project: Project; contents: Record<string, Content>; offset: number; initialLayerId?: string; defaultImplementation?: string; onClose: () => void; onAccepted: () => void }) {
  const floatingRef=useRef<HTMLElement>(null), headerProps=useFloatingWindow(floatingRef);
  const schema = tool.input_schema;
  const [values, setValues] = useState<Record<string, any>>({}), [name, setName] = useState(toolName(tool) + '结果'), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [listDrafts, setListDrafts] = useState<Record<string, string>>({}), [queryType, setQueryType] = useState('string');
  const initialEngine = defaultImplementation || contractFor(tool)?.id || 'python';
  const [implementation, setImplementation] = useState(initialEngine), [implementations, setImplementations] = useState<any[]>([{ id: 'python', available: true }]);
  useEffect(() => { setImplementation(initialEngine); }, [initialEngine]);
  useEffect(() => { const abort = new AbortController(); api('GET', '/v1/implementations', undefined, abort.signal).then(v => setImplementations(v.implementations.filter((i: any) => i.tool_id === tool.id))).catch(() => {}); return () => abort.abort(); }, [tool.id]);
  const [position] = useState({ x: 12 + offset * 16, y: 52 + offset * 16 });

  const fields = Object.entries(schema.properties || {}).filter(([key]) => !['coordinate', 'geometry'].includes(key) && !(key === 'dataset_id' && schema.properties.source));
  const options = project.layers.map(l => ({ ...l, kind: contents[l.id]?.kind || (l.resource.kind === 'raster' ? 'raster' : 'vector') }));
  function compatible(node: any, key?: string) {
    const kinds = node.properties?.kind?.enum || [node.properties?.kind?.const];
    return options.filter(l => kinds.includes(l.resource.kind) && (kinds.includes('raster') ? l.kind === 'raster' : l.kind === 'vector') &&
      (!((tool.id === 'vector.intersection' && key === 'right') || ['vector.difference','vector.dissolve'].includes(tool.id)) || contents[l.id]?.descriptor?.geometry_types?.every((kind: string) => ['Polygon', 'MultiPolygon'].includes(kind))));
  }
  function sourceContent(input: Record<string, any>) {
    const layer = options.find(l => input.source ? l.resource.kind === input.source.kind && l.resource.id === input.source.id : l.resource.kind === 'dataset' && l.resource.id === input.dataset_id);
    return layer ? contents[layer.id] : undefined;
  }
  const selectedContent = sourceContent(values), queryFields = selectedContent?.descriptor?.fields || [];
  const queryField = queryFields.find((field: any) => field.name === values.field);
  const bounds = selectedContent?.bounds || selectedContent?.descriptor?.bounds || selectedContent?.descriptor?.bbox;
  useEffect(() => {
    const initial: Record<string, any> = {};
    for (const [key, raw] of fields) {
      const node = resolveInput(schema, raw), kind = formKind(key, node, tool.id);
      if (kind === 'reference' || key === 'dataset_id') {
        const list = key === 'dataset_id' ? options.filter(l => l.resource.kind === 'dataset') : compatible(node, key);
        const layer = preferredLayer(list, initialLayerId);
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
    setValues(initial); setListDrafts({}); setQueryType('string');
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
  const listError = Object.entries(listDrafts).map(([key, draft]) => parseIntegerList(draft, resolveInput(schema, schema.properties[key]).maxItems).error).find(Boolean);
  const rasterEngine = contractFor(tool)?.kind === 'raster';
  const validation = listError || validateForm(schema, values, tool.id, queryFields, availableReferences) || (rasterEngine ? rasterParameterError(tool, values, selectedContent?.descriptor) || (implementation === contractFor(tool)?.id ? browserRasterSourceError(selectedContent?.descriptor) : '') : '');
  const engines = engineOptions(tool, implementations);
  function change(key: string, value: any, keepEmpty = false) {
    setValues(v => {
      let next = { ...v };
      if (value === undefined || value === '' && !keepEmpty) delete next[key]; else next[key] = value;
      if (['source', 'dataset_id'].includes(key)) {
        if (tool.id === 'vector.query') next = queryFieldValues(next, undefined);
        if (tool.id === 'raster.clip') {
          const content = sourceContent(next), extent = content?.bounds || content?.descriptor?.bounds;
          if (extent) next.bbox = [...extent]; else delete next.bbox;
        }
      }
      return next;
    });
  }
  async function run() {
    if (validation) return;
    setBusy(true); setError('');
    try {
      await api('POST', '/v1/projects/' + project.id + '/tasks', { request_key: crypto.randomUUID(), tool_id: tool.id, implementation_id: implementation, input: values, output_name: name });
      onAccepted();
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <section ref={floatingRef} className="gs-tool" role="dialog" aria-label={toolName(tool) + '工具'} style={{ left: position.x, top: position.y, ...(supportsBrowser(tool) ? { height: 620 } : {}) }}>
    <header {...headerProps}><span>{toolName(tool)}</span><button onClick={onClose} aria-label="关闭工具窗口">×</button></header>
    <p className="gs-description">{toolDescription(tool)}</p>
    <fieldset className="gs-tool-fields gs-tool-parameters" disabled={busy}>
      {engines.length > 1 && <label><span>执行引擎</span><select aria-label="执行引擎" value={implementation} onChange={e => setImplementation(e.target.value)}>{engines.map(i => <option key={i.id} value={i.id} disabled={!i.available}>{i.label}{i.available ? '' : ' · 当前不可用'}</option>)}</select></label>}
      {fields.map(([key, raw]) => {
        const node = resolveInput(schema, raw), required = schema.required?.includes(key), kind = formKind(key, node, tool.id);
        const label = tool.id === 'raster.index' && ['band_a', 'band_b'].includes(key) ? spectralLabels[values.index]?.[key === 'band_a' ? 0 : 1] || labels[key] : labels[key] || node.title || key;
        if (tool.id === 'vector.query' && key === 'field') return <label key={key}><span>{label}</span><select value={values.field === undefined ? '' : 'field:' + values.field} onChange={e => {
          const field = e.target.value === '' ? undefined : e.target.value.slice(6), type = queryFields.find((item: any) => item.name === field)?.type;
          setQueryType(Object.hasOwn(scalarLabels, type) ? type : 'string');
          setValues(v => { const next = queryFieldValues(v, field); if (type === 'null') next.value = null; return next; });
        }}><option value="">不筛选属性</option>{queryFields.map((field: any) => <option key={field.name} value={'field:' + field.name}>{field.name || '（空字符串字段名）'} / {scalarLabels[field.type] || '混合类型'}</option>)}</select></label>;
        if (tool.id === 'vector.query' && ['operator', 'value'].includes(key) && values.field === undefined) return null;
        if (kind === 'query-value') return <React.Fragment key={key}>{queryField?.type === 'mixed' && <label><span>比较值类型</span><select value={queryType} onChange={e => { setQueryType(e.target.value); change('value', e.target.value === 'null' ? null : undefined); }}>{Object.entries(scalarLabels).map(([type, text]) => <option key={type} value={type}>{text}</option>)}</select></label>}<label><span>{label}（{scalarLabels[queryType]}）</span>{queryType === 'boolean' ? <select value={values.value === undefined ? '' : String(values.value)} onChange={e => change(key, parseScalar(e.target.value, queryType))}><option value="">选择布尔值</option><option value="true">真（true）</option><option value="false">假（false）</option></select> : <input type={queryType === 'number' ? 'number' : 'text'} step="any" disabled={queryType === 'null'} value={queryType === 'null' ? 'null' : values.value ?? ''} onChange={e => change(key, parseScalar(e.target.value, queryType), queryType === 'string')} />}</label></React.Fragment>;
        if (kind === 'bbox') return <fieldset key={key} style={{ border: '1px solid var(--gs-line)', margin: '11px 0', padding: '8px' }}><legend>{label}{required ? ' *' : ''}</legend>{!required && <label><input type="checkbox" checked={values[key] !== undefined} onChange={e => change(key, e.target.checked ? bounds ? [...bounds] : ['', '', '', ''] : undefined)} />启用范围筛选</label>}{(required || values[key] !== undefined) && <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>{['西（经度）', '南（纬度）', '东（经度）', '北（纬度）'].map((direction, index) => <label key={direction} style={{ flex: '1 1 90px', minWidth: 0 }}><span>{direction}</span><input style={{ width: '100%' }} type="number" step="any" value={values[key]?.[index] ?? ''} onChange={e => { const extent = [...(values[key] || ['', '', '', ''])]; extent[index] = e.target.value === '' ? '' : Number(e.target.value); change(key, extent); }} /></label>)}</div>}</fieldset>;
        if (kind === 'integers') return <label key={key}><span>{label}{required ? ' *' : ''}</span><input value={listDrafts[key] ?? values[key]?.join(', ') ?? ''} placeholder="4, 5, 6（逗号分隔）" onChange={e => { const draft = e.target.value; setListDrafts(v => ({ ...v, [key]: draft })); const parsed = parseIntegerList(draft, node.maxItems); change(key, parsed.value); }} /></label>;
        if (kind === 'unsupported') return <div key={key} className="gs-muted">{label}：{required ? '此必填参数面板待完善，请通过 GIS 助手调用' : '使用默认设置'}</div>;
        if (key === 'elevation_unit') return <React.Fragment key={key}><label><span>{label} *</span><select value={values[key] ?? ''} onChange={e => change(key, e.target.value || undefined)}><option value="">请选择高程单位</option>{node.enum.map((value: string) => <option key={value} value={value}>{optionLabels[value] || value}</option>)}</select></label><div className="gs-muted">源波段声明单位：{selectedContent?.descriptor?.bands?.find((band: any) => band.index === (values.band || 1))?.unit || '未声明，请核对数据来源'}</div></React.Fragment>;
        const reference = kind === 'reference';
        const choices = reference ? compatible(node, key) : key === 'dataset_id' ? options.filter(l => l.resource.kind === 'dataset') : [];
        return <label key={key}><span>{label}{required ? ' *' : ''}</span>{reference || key === 'dataset_id' ? <select value={key === 'dataset_id' ? values[key] || '' : values[key]?.id || ''} onChange={e => { const layer = choices.find(l => l.resource.id === e.target.value); change(key, layer ? key === 'dataset_id' ? layer.resource.id : { kind: layer.resource.kind, id: layer.resource.id } : undefined); }}><option value="">选择图层</option>{choices.map(l => <option key={l.id} value={l.resource.id}>{l.name}</option>)}</select> : node.enum ? <select value={values[key] ?? ''} onChange={e => change(key, e.target.value === '' ? undefined : node.type === 'number' || node.type === 'integer' ? Number(e.target.value) : e.target.value)}><option value="">{required ? '请选择' : '默认'}</option>{node.enum.map((v: any) => <option key={String(v)} value={v}>{optionLabels[String(v)] || String(v)}</option>)}</select> : node.type === 'boolean' ? <input type="checkbox" checked={Boolean(values[key])} onChange={e => change(key, e.target.checked)} /> : <input type={node.type === 'string' ? 'text' : 'number'} value={values[key] ?? ''} min={node.minimum ?? node.exclusiveMinimum} max={node.maximum ?? node.exclusiveMaximum} step={node.type === 'integer' ? 1 : 'any'} onChange={e => change(key, e.target.value === '' ? undefined : node.type === 'string' ? e.target.value : Number(e.target.value))} />}</label>;
      })}
      <label><span>结果名称</span><input value={name} onChange={e => setName(e.target.value)} /></label>
    </fieldset>
    {validation && <p className="gs-error" role="status">{String(validation).replace(/^([a-z_]+)：/, (_, key) => (labels[key] || key) + '：')}</p>}
    {error && <p className="gs-error" role="alert">{error}</p>}
    {implementation === contractFor(tool)?.id ? <BrowserAnalysis tool={tool} input={values} project={project} contents={contents} name={name} validation={validation || ''} onBusy={setBusy} onAccepted={onAccepted}/> : <footer><span>{busy ? '正在提交…' : '计算结果将保存为工程图层或产物'}</span><button onClick={run} disabled={busy || Boolean(validation) || !name.trim()} className="gs-primary">运行分析</button></footer>}
  </section>;
}

export function ToolDialog(props: React.ComponentProps<typeof StandardToolDialog>) {
  return ['map.thematic', 'map.raster'].includes(props.tool.id) ? <CartographyDialog {...props} /> : <StandardToolDialog {...props} />;
}
