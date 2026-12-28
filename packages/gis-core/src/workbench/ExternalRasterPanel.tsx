import React, {useEffect, useRef, useState} from 'react';
import {api, toolName, type Content, type Layer, type Project, type Task, type Tool} from './api.ts';
import {useTaskSubmission} from './useTaskSubmission.ts';
import {TaskSubmissionFooter} from './TaskSubmissionFooter.tsx';
import {useDockedPanel} from './WorkspaceViews.tsx';
import {useFloatingWindow} from './useFloatingWindow.tsx';

type Props = {
  tool: Tool; project: Project; contents: Record<string, Content>; initialLayerId?: string;
  onAccepted: (task?: Task) => void; onViewTask?: (id: string) => void;
  dockedRight?: boolean; onToggleFloat?: () => void; onClose: () => void;
};

const policy = `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy"
  content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">`;

// Only the host knows the current resource and has access to the submission API.
function Preview({tool, project, layer, contents, onAccepted, onViewTask}: Props & {layer: Layer}) {
  const [html, setHtml] = useState('');
  const [error, setError] = useState('');
  const [draft, setDraft] = useState<unknown>(null);
  const [name, setName] = useState((toolName(tool) + ' · ' + layer.name).slice(0, 200));
  const submission = useTaskSubmission(project.id, onAccepted);
  const port = useRef<MessagePort | null>(null);
  const pending = useRef<AbortController | null>(null);
  const path = '/v1/projects/' + project.id + '/tool-panel';
  const version = layer.resource.version;
  const layerId = layer.id;
  const toolId = tool.id;
  useEffect(() => {
    const controller = new AbortController();
    api('POST', path, {tool_id:toolId, action:'open', layer_id:layerId, version}, controller.signal)
      .then(reply => setHtml(policy + reply.html))
      .catch(reason => { if (!controller.signal.aborted) setError(reason.message); });
    return () => {
      controller.abort();
      port.current?.close();
      pending.current?.abort();
    };
  }, [path, toolId, layerId, version]);

  function connect(frame: HTMLIFrameElement) {
    port.current?.close();
    pending.current?.abort();
    setDraft(null);
    const channel = new MessageChannel();
    port.current = channel.port1;
    let preview: {id: number; input: unknown} | undefined;
    channel.port1.onmessage = async event => {
      const {id, action, params} = event.data || {};
      if (action === 'displayed') {
        if (preview && id === preview.id) setDraft(preview.input);
        return;
      }
      preview = undefined;
      setDraft(null);
      pending.current?.abort();
      if (action !== 'image' && action !== 'preview') return;
      const controller = new AbortController();
      pending.current = controller;
      try {
        const result = await api('POST', path, {tool_id:toolId, layer_id:layerId, version, action, params},
          controller.signal, 120_000);
        if (controller.signal.aborted) return;
        const {input, ...display} = result;
        if (action === 'preview' && input?.source?.kind === layer.resource.kind &&
            input?.source?.id === layer.resource.id) preview = {id, input};
        channel.port1.postMessage({id, ...display});
      } catch (reason) {
        if (!controller.signal.aborted) channel.port1.postMessage({id, error:(reason as Error).message});
      }
    };
    const {descriptor, preview_raster_style:style} = contents[layer.id];
    const {width, height, count} = descriptor;
    frame.contentWindow?.postMessage({width, height, count, style}, '*', [channel.port2]);
  }

  return <>
    {error ? <p role="alert" className="gs-error">{error}</p> : html ?
      <iframe sandbox="allow-scripts" title={toolName(tool)} srcDoc={html}
        style={{border:0, width:'100%', flex:'1 0 365px', minHeight:365, colorScheme:'normal'}}
        onLoad={event => connect(event.currentTarget)} /> : <p role="status">正在打开影像面板…</p>}
    <label style={{display:'flex', alignItems:'center', gap:12, padding:'8px 14px'}}>输出图层
      <input value={name} style={{flex:1, minWidth:0}} maxLength={200} disabled={submission.busy}
        onChange={event => setName(event.target.value)}/>
    </label>
    <TaskSubmissionFooter submission={submission} disabled={!draft} onViewTask={onViewTask}
      payload={{tool_id:toolId, input:draft, output_name:name, publish_layer:true}}
      hint={draft ? '确认预览后生成新图层' : '先在影像上完成预览'} action="保存到工程"/>
  </>;
}

export function ExternalRasterPanel(props: Props) {
  const {project, contents, tool, dockedRight, onToggleFloat, onClose} = props;
  const [selection, setSelection] = useState<string>();
  const rasters = project.layers.filter(item => contents[item.id]?.kind === 'raster');
  const imagery = rasters.filter(item => contents[item.id].descriptor.role !== 'mask');
  const layer = rasters.find(item => item.id === selection)
    || imagery.find(item => item.id === props.initialLayerId) || imagery[0] || rasters[0];
  // A published mask is inserted at the top of the layer list. Keep the input
  // and the current preview stable when the project refreshes after submission.
  const layerId = layer?.id;
  useEffect(() => {
    if (layerId && selection !== layerId) setSelection(layerId);
  }, [layerId, selection]);
  const dock = useDockedPanel();
  const docked = dock || !!dockedRight;
  const ref = useRef<HTMLElement>(null);
  const header = useFloatingWindow(ref, docked);
  return <section ref={ref} className="gs-tool" role={docked?'region':'dialog'} data-workspace-panel={docked||undefined}
    style={dock ? {height:'min(800px, 79vh)', maxWidth:1080, minHeight:570}
      : docked ? undefined : {left:'5%', top:16, width:880, height:720}} aria-label={toolName(tool)}>
    <header {...(docked ? {} : header)}><span>{toolName(tool)}</span>
      {!dock && <div className="gs-tool-header-actions">
        {onToggleFloat && <button className="gs-tool-mode-btn" onClick={onToggleFloat}
          aria-label={dockedRight?'切换为浮动窗口':'停靠到右侧面板'}>{dockedRight?'↗':'⇥'}</button>}
        <button onClick={onClose} aria-label="关闭工具窗口">×</button>
      </div>}
    </header>
    {layer ? <>
      <label style={{display:'flex', alignItems:'center', gap:12, padding:'8px 14px'}}>输入影像
        <select value={layer.id} onChange={event => setSelection(event.target.value)} style={{flex:1, minWidth:0}}>
          {rasters.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      <Preview {...props} layer={layer} key={[layer.id,layer.resource.id,layer.resource.version].join('/')}/>
    </> : <p className="gs-description">请先导入一幅带坐标的 GeoTIFF 影像。</p>}
  </section>;
}
