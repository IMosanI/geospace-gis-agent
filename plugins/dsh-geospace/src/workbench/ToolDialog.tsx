import React, { useEffect, useRef, useState } from 'react';
import type { Content, Project, Tool } from './api';
import { api, toolName, toolDescription } from './api';

const dollar = String.fromCharCode(36);
const labels: Record<string, string> = { source: '输入图层', target: '目标图层', mask: '裁剪区域', distance: '缓冲距离', unit: '距离单位', dissolve: '融合相邻缓冲区', band: '波段', band_a: '第一波段', band_b: '第二波段', red_band: '红光波段', nir_band: '近红外波段', threshold: '阈值', value: '比较值', field: '字段', title: '地图标题', color: '颜色', operator: '比较方式', min_area: '最小面积', regions: '区域图层', reference: '参考值', sign: '方向约定', quantity: '形变量类型', dataset_id: '输入数据' };
function resolve(schema: any, node: any): any {
  if (node?.[dollar + 'ref']) return resolve(schema, schema[dollar + 'defs']?.[node[dollar + 'ref'].split('/').at(-1)]);
  if (node?.anyOf) return resolve(schema, node.anyOf.find((v: any) => v.type !== 'null'));
  return node || {};
}
export function ToolDialog({ tool, project, contents, offset, onClose, onAccepted, defaultImplementation = 'python' }: { tool: Tool; project: Project; contents: Record<string, Content>; offset: number; defaultImplementation?: string; onClose: () => void; onAccepted: () => void }) {
  const schema = tool.input_schema;
  const [values, setValues] = useState<Record<string, any>>({}), [name, setName] = useState(toolName(tool) + '结果'), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [implementation, setImplementation] = useState(defaultImplementation), [implementations, setImplementations] = useState<any[]>([]);
  useEffect(() => { setImplementation(defaultImplementation); }, [defaultImplementation]);
  useEffect(() => { const abort = new AbortController(); api('GET', '/v1/implementations', undefined, abort.signal).then(v => setImplementations(v.implementations.filter((i: any) => i.tool_id === tool.id))).catch(() => {}); return () => abort.abort(); }, [tool.id]);
  const [position, setPosition] = useState({ x: 12 + offset * 16, y: 52 + offset * 16 });
  const drag = useRef<any>(null);
  const fields = Object.entries(schema.properties || {}).filter(([key]) => !['coordinate', 'geometry'].includes(key) && !(key === 'dataset_id' && schema.properties.source));
  const options = project.layers.map(l => ({ ...l, kind: contents[l.id]?.kind || (l.resource.kind === 'raster' ? 'raster' : 'vector') }));
  function compatible(node: any) {
    const kinds = node.properties?.kind?.enum || [node.properties?.kind?.const];
    return options.filter(l => kinds.includes(l.resource.kind) && (kinds.includes('raster') ? l.kind === 'raster' : l.kind === 'vector'));
  }
  useEffect(() => {
    const initial: Record<string, any> = {};
    for (const [key, raw] of fields) {
      const node = resolve(schema, raw);
      const ref = node.type === 'object' && node.properties?.kind && node.properties?.id;
      if (ref || key === 'dataset_id') {
        const list = key === 'dataset_id' ? options.filter(l => l.resource.kind === 'dataset') : compatible(node);
        if (list[0]) initial[key] = key === 'dataset_id' ? list[0].resource.id : { kind: list[0].resource.kind, id: list[0].resource.id };
      } else if ((raw as any).default !== undefined && (raw as any).default !== null) initial[key] = (raw as any).default;
      else if (node.default !== undefined && node.default !== null) initial[key] = node.default;
      else if (node.enum?.length && schema.required?.includes(key)) initial[key] = node.enum[0];
    }
    if (tool.id === 'vector.buffer') { initial.distance = 1000; initial.unit = 'm'; }
    setValues(initial);
  }, [tool.id]);
  const unsupported = fields.filter(([key, raw]) => { const n = resolve(schema, raw); return schema.required?.includes(key) && !['string', 'number', 'integer', 'boolean'].includes(n.type) && !(n.type === 'object' && n.properties?.kind && n.properties?.id); });
  async function run() {
    setBusy(true); setError('');
    try {
      await api('POST', '/v1/projects/' + project.id + '/tasks', { request_key: crypto.randomUUID(), tool_id: tool.id, implementation_id: implementation, input: values, output_name: name });
      onAccepted();
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <section className="gs-tool" role="dialog" aria-label={toolName(tool) + '工具'} style={{ left: position.x, top: position.y }}>
    <header onPointerDown={event => { if ((event.target as HTMLElement).closest('button,input')) return; drag.current = { x: event.clientX - position.x, y: event.clientY - position.y }; event.currentTarget.setPointerCapture(event.pointerId); }} onPointerMove={event => { if (drag.current) setPosition({ x: Math.max(0, event.clientX - drag.current.x), y: Math.max(0, event.clientY - drag.current.y) }); }} onPointerUp={() => { drag.current = null; }}><span>{toolName(tool)}</span><button onClick={onClose} aria-label="关闭工具窗口">×</button></header>
    <p className="gs-description">{toolDescription(tool)}</p>
    <div className="gs-tool-fields">
      {implementations.length > 1 && <label><span>执行引擎</span><select value={implementation} onChange={e => setImplementation(e.target.value)}>{implementations.map(i => <option key={i.id} value={i.id} disabled={!i.available}>{i.id === 'python' ? 'Python GIS' : 'QGIS Processing'}{i.available ? '' : ' · 当前不可用'}</option>)}</select></label>}
      {fields.map(([key, raw]) => {
        const node = resolve(schema, raw), required = schema.required?.includes(key);
        const reference = node.type === 'object' && node.properties?.kind && node.properties?.id;
        if (!reference && !['string', 'number', 'integer', 'boolean'].includes(node.type)) return <div key={key} className="gs-muted">{labels[key] || key}：{required ? '此参数面板待完善，当前可通过 GIS 助手调用' : '使用默认设置'}</div>;
        const choices = reference ? compatible(node) : key === 'dataset_id' ? options.filter(l => l.resource.kind === 'dataset') : [];
        const change = (value: any) => setValues(v => { const next = { ...v }; if (value === '') delete next[key]; else next[key] = value; return next; });
        return <label key={key}><span>{labels[key] || node.title || key}{required ? ' *' : ''}</span>{reference || key === 'dataset_id' ? <select value={key === 'dataset_id' ? values[key] || '' : values[key]?.id || ''} onChange={e => { const layer = choices.find(l => l.resource.id === e.target.value); change(layer ? key === 'dataset_id' ? layer.resource.id : { kind: layer.resource.kind, id: layer.resource.id } : ''); }}><option value="">选择图层</option>{choices.map(l => <option key={l.id} value={l.resource.id}>{l.name}</option>)}</select> : node.enum ? <select value={values[key] ?? ''} onChange={e => change(node.type === 'number' || node.type === 'integer' ? Number(e.target.value) : e.target.value)}><option value="">默认</option>{node.enum.map((v: any) => <option key={String(v)} value={v}>{{ m: '米', km: '千米', eq: '等于', gte: '大于等于', lte: '小于等于', contains: '包含', intersects: '相交', mm: '毫米', cm: '厘米' }[String(v)] || String(v)}</option>)}</select> : node.type === 'boolean' ? <input type="checkbox" checked={Boolean(values[key])} onChange={e => change(e.target.checked)} /> : <input type={node.type === 'string' ? 'text' : 'number'} value={values[key] ?? ''} min={node.minimum ?? node.exclusiveMinimum} step={node.type === 'integer' ? 1 : 'any'} onChange={e => change(e.target.value === '' ? '' : node.type === 'string' ? e.target.value : Number(e.target.value))} />}</label>;
      })}
      <label><span>结果名称</span><input value={name} onChange={e => setName(e.target.value)} /></label>
    </div>
    {error && <p className="gs-error" role="alert">{error}</p>}
    <footer><span>{busy ? '正在提交…' : '计算结果将保存为工程图层或产物'}</span><button onClick={run} disabled={busy || unsupported.length > 0 || !name.trim()} className="gs-primary">运行分析</button></footer>
  </section>;
}
