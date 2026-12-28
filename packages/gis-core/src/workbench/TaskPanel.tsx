import React, {useEffect, useMemo, useRef, useState} from 'react';
import type {Content, Task, Tool} from './api.ts';
import {toolName} from './api.ts';
import {canReplay} from './taskReplay.mjs';
import {emptyVector} from './resultPresentation.mjs';

const states: Record<string, string> = {queued: '排队中', running: '计算中', cancelling: '正在取消', cancelled: '已取消', succeeded: '已完成', failed: '失败'};
const filters = [{id: 'all', label: '全部'}, {id: 'active', label: '进行中'}, {id: 'succeeded', label: '已完成'}, {id: 'failed', label: '需关注'}] as const;
const active = (task: Task) => ['queued', 'running', 'cancelling'].includes(task.status);
const matchesFilter = (task: Task, filter: string) => filter === 'all' || (filter === 'active' ? active(task) : filter === 'failed' ? ['failed', 'cancelled'].includes(task.status) : task.status === filter);

type Props = {
  tasks: Task[]; tools: Tool[]; contents: Record<string, Content>; notice: string; pythonEnabled: boolean;
  focusTask?: {id:string};
  onReplay?: (task:Task)=>void;
  onOtsu?: (task: Task)=>void;
  onReport?: (id:string)=>void; onResult: (id: string) => void; onDiagnostics: (id: string) => void;
  onPython: (id: string) => void; onTable: (id: string) => void; onMap: (id: string) => void;
  onDownload: (task: Task) => void; onCancel: (id: string) => Promise<void>;
};

export function TaskPanel({tasks, tools, contents, notice, pythonEnabled, focusTask, onReplay, onOtsu, onReport, onResult, onDiagnostics, onPython, onTable, onMap, onDownload, onCancel}: Props) {
  const [filter, setFilter] = useState<string>('all'), [search, setSearch] = useState('');
  const [pending, setPending] = useState<Set<string>>(() => new Set()), [error, setError] = useState('');
  const cancelling = useRef(new Set<string>());
  const target = useRef<HTMLElement>(null);
  useEffect(() => { if(focusTask){setSearch('');setFilter('all');} }, [focusTask]);
  const names = useMemo(() => new Map(tools.map(tool => [tool.id, toolName(tool)])), [tools]);
  const name = (task: Task) => task.request.output_name || names.get(task.request.tool_id) || 'GIS 分析';
  const query = search.trim().normalize('NFKC').toLowerCase();
  const visible = tasks.filter(task => matchesFilter(task, filter) && [name(task), names.get(task.request.tool_id), task.request.tool_id].join(' ').normalize('NFKC').toLowerCase().includes(query));
  // Keep the server's chronological order within each group; active work comes first.
  const ordered = [...visible.filter(active), ...visible.filter(task => !active(task))];
  const targetVisible=ordered.some(task=>task.id===focusTask?.id);
  useEffect(()=>{
    if(!targetVisible)return;
    target.current?.scrollIntoView?.({block:'nearest'});
    target.current?.focus({preventScroll:true});
  }, [focusTask,targetVisible]);
  async function cancel(id: string) {
    if (cancelling.current.has(id)) return;
    cancelling.current.add(id); setPending(new Set(cancelling.current)); setError('');
    try { await onCancel(id); }
    catch (e) { setError(e instanceof Error ? e.message : '取消失败，请重试'); }
    finally { cancelling.current.delete(id); setPending(new Set(cancelling.current)); }
  }
  return <section className="gs-tasks-panel" aria-label="任务与成果">
    <p className="gs-tasks-summary" role="status">{tasks.filter(active).length} 项进行中 · {tasks.filter(task => task.status === 'succeeded').length} 项已完成</p>
    <input type="search" aria-label="搜索任务与成果" placeholder="搜索成果名称或分析工具" value={search} onChange={event => setSearch(event.target.value)}/>
    <div className="gs-task-filters" role="group" aria-label="筛选任务状态">{filters.map(item => <button key={item.id} aria-pressed={filter === item.id} onClick={() => setFilter(item.id)}>{item.label} ({tasks.filter(task => matchesFilter(task, item.id)).length})</button>)}</div>
    {notice && <p role="status">{notice}</p>}{error && <p className="gs-error" role="alert">{error}</p>}
    <div className="gs-task-list">
      {!tasks.length ? <div className="gs-empty"><strong>还没有分析任务</strong><p>添加数据后，打开“分析工具”或向 GIS 助手描述目标。任务进度、成果和失败诊断都会保存在这里。</p></div> : !ordered.length ? <div className="gs-empty"><p>没有符合条件的任务。</p><button onClick={() => {setSearch(''); setFilter('all');}}>清除筛选</button></div> : ordered.map(task => <article className="gs-task" data-task-id={task.id} key={task.id} ref={task.id===focusTask?.id?target:undefined} tabIndex={task.id===focusTask?.id?-1:undefined}>
        <div><strong>{name(task)}</strong><span className={'gs-state ' + task.status}>{task.status === 'queued' && task.request.tool_id === 'python.run' && !task.execution?.confirmed ? '待确认代码' : states[task.status] || task.status}</span></div>
        <small className="gs-muted">{names.get(task.request.tool_id) || task.request.tool_id}</small>
        {task.output_layer_id && ['raster.ndvi','raster.index'].includes(task.request.tool_id) &&
          contents[task.output_layer_id]?.descriptor?.provenance?.operation?.warnings?.map((warning:string)=>
            <p role="alert" key={warning}>{warning}</p>)}
        {task.error && <p className="gs-error">{task.error}</p>}
        <footer>
          {['failed', 'cancelled'].includes(task.status) && <button onClick={() => onDiagnostics(task.id)}>查看诊断</button>}
          {task.request.tool_id === 'python.run' && pythonEnabled && <button onClick={() => onPython(task.id)}>{task.status === 'queued' && !task.execution?.confirmed ? '查看代码并确认' : '查看Python输出'}</button>}
          {onReplay && canReplay(task) && tools.some(t=>t.id===task.request.tool_id) &&
            <button onClick={()=>onReplay(task)}>编辑参数并重跑</button>}
          {onOtsu && task.status === 'succeeded' && task.output_layer_id && task.artifact_id &&
            task.request.tool_id === 'raster.index' && task.request.input?.index === 'MNDWI' &&
            <button onClick={() => onOtsu(task)}>用此结果运行 Otsu</button>}
          {task.output_layer_id && <button className="gs-result-action" onClick={() => onResult(task.output_layer_id!)}>{emptyVector(contents[task.output_layer_id]) ? '查看空结果说明' : '查看结果'}</button>}
          {task.artifact_id && (tools.find(tool=>tool.id===task.request.tool_id)?.output_kind==='DatasetSummary' || ['vector.summary','vector.frequency','raster.jenks','raster.governance_grid','raster.otsu','raster.change_matrix','raster.class_majority','raster.stats','raster.ndvi','raster.index'].includes(task.request.tool_id)) && onReport && <button onClick={()=>onReport(task.artifact_id!)}>查看统计报告</button>}
          {task.artifact_id && task.request.tool_id.startsWith('db.') && <button onClick={() => onTable(task.id)}>查看表格</button>}
          {task.artifact_id && ['map.thematic', 'map.raster'].includes(task.request.tool_id) && <button onClick={() => onMap(task.artifact_id!)}>查看地图</button>}
          {task.artifact_id && <button onClick={() => onDownload(task)}>下载成果</button>}
          {['queued', 'running'].includes(task.status) && <button disabled={pending.has(task.id)} onClick={() => void cancel(task.id)}>{pending.has(task.id) ? '正在取消…' : '取消任务'}</button>}
        </footer>
      </article>)}
    </div>
  </section>;
}
