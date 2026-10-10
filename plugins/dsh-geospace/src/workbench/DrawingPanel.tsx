import { useFloatingWindow } from "./useFloatingWindow";
import React, { useEffect, useReducer, useRef, useState } from 'react';
import { api } from './api';
import { drawingCollection, drawingPayloadError, drawingPreview, drawingReducer, drawingSubmission, finishError, initialDrawing } from './drawing.mjs';

type DrawingClick = (coordinates: [number, number]) => void;
type Props = { projectId: string; onRegisterHandler: (handler: DrawingClick | null) => void; onPreview: (collection: any | null) => void; onSaved: (receipt: any) => void | Promise<void>; onClose: () => void };

export function DrawingPanel({ projectId, onRegisterHandler, onPreview, onSaved, onClose }: Props) {
  const floatingRef=useRef<HTMLElement>(null), headerProps=useFloatingWindow(floatingRef);
  const [state, dispatch] = useReducer(drawingReducer, undefined, initialDrawing);
  const [name, setName] = useState('绘制图层'), [featureName, setFeatureName] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const callbacks = useRef({ onRegisterHandler, onPreview, onSaved, onClose }), featureNameRef = useRef(featureName);
  callbacks.current = { onRegisterHandler, onPreview, onSaved, onClose }; featureNameRef.current = featureName;
  const busyRef = useRef(false), alive = useRef(true), abort = useRef<AbortController | null>(null), submission = useRef<any>(null);
  const payload = { name: name.trim(), geojson: drawingCollection(state) };
  const validation = state.vertices.length ? '请先完成或取消当前要素，再保存图层' : drawingPayloadError(payload);
  useEffect(() => {
    alive.current = true;
    callbacks.current.onRegisterHandler(coordinates => {
      if (!busyRef.current) dispatch({ type: 'click', coordinates, id: crypto.randomUUID(), name: featureNameRef.current });
    });
    return () => { alive.current = false; abort.current?.abort(); callbacks.current.onRegisterHandler(null); callbacks.current.onPreview(null); };
  }, []);
  useEffect(() => { onPreview(drawingPreview(state)); }, [state.features, state.vertices, onPreview]);
  async function save() {
    if (busyRef.current || validation) return;
    const attempt = drawingSubmission(submission.current, payload, () => crypto.randomUUID(), projectId);
    submission.current = attempt; busyRef.current = true; setBusy(true); setError('');
    const controller = new AbortController(); abort.current = controller;
    try {
      const receipt = await api('POST', '/v1/projects/' + projectId + '/drawings', { request_key: attempt.request_key, ...payload }, controller.signal);
      if (!alive.current || controller.signal.aborted) return;
      await callbacks.current.onSaved(receipt);
      if (alive.current) callbacks.current.onClose();
    } catch (e: any) { if (alive.current && !controller.signal.aborted) setError(e.message || '保存绘制图层失败，请重试'); }
    finally { busyRef.current = false; if (alive.current) setBusy(false); }
  }
  return <section ref={floatingRef} className="gs-tool gs-drawing" role="dialog" aria-label="绘制地图要素" style={{ left: 20, top: 60 }}>
    <header {...headerProps}><span>绘制地图要素</span><button onClick={onClose} aria-label="关闭绘制窗口">×</button></header>
    <p className="gs-description">点击地图添加点或线、面的顶点。图形保留在本地草稿中，保存后成为工程图层。</p>
    <div className="gs-tool-fields">
      <label><span>图层名称</span><input maxLength={200} value={name} disabled={busy} onChange={event => { setName(event.target.value); setError(''); }} /></label>
      <label><span>绘制类型</span><select value={state.mode} disabled={busy || state.vertices.length > 0} onChange={event => dispatch({ type: 'mode', mode: event.target.value })}><option value="Point">点</option><option value="LineString">线</option><option value="Polygon">面</option></select></label>
      <label><span>要素名称（可选）</span><input maxLength={200} placeholder="留空自动命名" value={featureName} disabled={busy} onChange={event => setFeatureName(event.target.value)} /></label>
      <p className="gs-muted">草稿中已完成 {state.features.length} 个要素{state.vertices.length ? ' · 当前 ' + state.vertices.length + ' 个顶点' : ''}。{state.mode === 'Point' ? '每次点击直接加入一个点。' : state.mode === 'LineString' ? '至少两个不同顶点，完成后加入草稿。' : '至少三个不同且不共线的顶点，完成时自动闭合。'}</p>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button disabled={busy || state.mode === 'Point' || Boolean(finishError(state))} onClick={() => dispatch({ type: 'finish', id: crypto.randomUUID(), name: featureName })}>完成要素</button>
        <button disabled={busy || !state.history.length} onClick={() => dispatch({ type: 'undo' })}>撤销</button>
        <button disabled={busy || !state.vertices.length} onClick={() => dispatch({ type: 'cancel' })}>取消当前要素</button>
        <button disabled={busy || !state.features.length && !state.vertices.length} onClick={() => dispatch({ type: 'clear' })}>清空草稿</button>
      </div>
      {state.vertices.length > 0 && <p className="gs-muted">{finishError(state) || '可以完成当前要素；完成后仍属于未保存草稿。'}</p>}
      {validation && state.features.length > 0 && <p className="gs-muted">{validation}</p>}
    </div>
    {(error || state.error) && <p className="gs-error" role="alert">{error || state.error}</p>}
    <footer><span>{busy ? '正在保存…' : '仅保存已完成要素 · WGS84'}</span><button className="gs-primary" disabled={busy || Boolean(validation)} onClick={save}>保存到工程</button></footer>
  </section>;
}
