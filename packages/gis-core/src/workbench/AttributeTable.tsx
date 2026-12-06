import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ATTRIBUTE_HEADER_HEIGHT, attributeFeatures, attributeColumns, attributeValue, attributeVirtualRange, formatAttribute, sortAttributeIndices, selectAttributeRange } from './attributeTable.mjs';
import attributeTableCss from './attribute-table.css';
import {AttributeCell} from './AttributeCell.tsx';
import { PanelResize } from './PanelResize.tsx';
import { WorkbenchMenu } from './WorkbenchMenu.tsx';
import { clampPanelSize, DEFAULT_PANEL_LAYOUT, PANEL_LIMITS, panelBounds } from './panelLayout.mjs';

export function AttributeTable({ name, geojson, kind, onClose, height = DEFAULT_PANEL_LAYOUT.tableHeight, maxHeight = PANEL_LIMITS.tableHeight.max, onHeightChange, selectedIndices = [], onSelect, onSelectionChange, onZoomSelection, onQuery, onLocation, selectionDisabled = false, onCalculate, onExport, onAnalyze, canSnapshot = true, onAttributeEdit, editHistory, attributeBusy = false, attributeError = '', resourceKey = '' }: { onAttributeEdit?:(operation:any)=>Promise<any>; editHistory?:any; attributeBusy?:boolean; attributeError?:string; resourceKey?:string; onCalculate?:()=>void; onExport?:()=>void; onAnalyze?:()=>void; canSnapshot?:boolean; selectedIndices?: number[]; onSelect?: (index: number, additive: boolean) => void; onSelectionChange?: (indices: number[]) => void; onZoomSelection?: (index?: number) => void; onQuery?: () => void; onLocation?: () => void; selectionDisabled?: boolean; name: string; geojson: any; kind: 'vector' | 'raster'; onClose: () => void; height?: number; maxHeight?: number; onHeightChange?: (height: number) => void }) {
  const features: any[] = useMemo(() => attributeFeatures(geojson), [geojson]);
  const columns: string[] = useMemo(() => attributeColumns(features), [features]);
  const defaultWidths=useMemo(()=>Object.fromEntries(columns.map(column=>{
    const value=features.slice(0,64).map(feature=>attributeValue(feature,column)).find(value=>value!=null);
    return [column,typeof value==='boolean'?100:typeof value==='number'?130:200];
  })),[columns,features]);
  const [widths,setWidths]=useState<Record<string,number>>({});
  const columnDrag=useRef<{column:string;pointer:number;x:number;width:number}|null>(null);
  const [sort, setSort] = useState<{ column: string; direction: 'asc' | 'desc' } | null>(null);
  const [scrollTop, setScrollTop] = useState(0), [viewportHeight, setViewportHeight] = useState(160);
  const bounds = panelBounds(PANEL_LIMITS.tableHeight.min, maxHeight), tableHeight = clampPanelSize(height, bounds.min, bounds.max, DEFAULT_PANEL_LAYOUT.tableHeight);
  const viewport = useRef<HTMLDivElement>(null), selectAll = useRef<HTMLInputElement>(null), anchor = useRef<number | null>(null);
  const [selectedOnly, setSelectedOnly] = useState(false);
  const [showHints, setShowHints] = useState(false);
  const [nextEdit, setNextEdit] = useState<{index:number;field:string}|null>(null);
  const [manageFields,setManageFields]=useState(false),[managedField,setManagedField]=useState(''),[renamed,setRenamed]=useState(''),[fieldError,setFieldError]=useState('');
  const field=columns.includes(managedField)?managedField:columns[0]||'';
  async function editField(operation:'rename'|'delete'){
    if(!onAttributeEdit||selectionDisabled||attributeBusy)return;
    setFieldError('');
    try{await onAttributeEdit({operation,field,...(operation==='rename'?{name:renamed}: {})});setRenamed('');}catch(reason:any){setFieldError(reason.message);}
  }
  const selected = useMemo(() => new Set(selectedIndices.filter(index => Number.isInteger(index) && index >= 0 && index < features.length)), [selectedIndices, features.length]);
  const sorted: number[] = useMemo(() => sortAttributeIndices(features, sort?.column, sort?.direction), [features, sort]);
  const indices = useMemo(() => selectedOnly ? sorted.filter(index => selected.has(index)) : sorted, [sorted, selectedOnly, selected]);
  const canSelect = !selectionDisabled && !!(onSelectionChange || onSelect);
  const visibleSelected = indices.filter(index => selected.has(index)).length;
  const allSelected = indices.length > 0 && visibleSelected === indices.length;
  useEffect(() => {
    setScrollTop(0); anchor.current = null;
    if (viewport.current) viewport.current.scrollTop = 0;
  }, [kind]);
  useEffect(()=>{if(sort&&!columns.includes(sort.column))setSort(null);},[columns,sort]);
  useEffect(()=>{if(!features.length){setSelectedOnly(false);anchor.current=null;}},[features.length]);
  useEffect(() => {
    setScrollTop(0);
    if (viewport.current) viewport.current.scrollTop = 0;
  }, [selectedOnly, indices.length]);
  useEffect(() => {
    if (selectAll.current) selectAll.current.indeterminate = visibleSelected > 0 && !allSelected;
  }, [visibleSelected, allSelected]);
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const measure = () => setViewportHeight(element.clientHeight);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [kind]);
  const range = attributeVirtualRange(indices.length, Math.max(0, scrollTop - ATTRIBUTE_HEADER_HEIGHT), Math.max(0, viewportHeight - ATTRIBUTE_HEADER_HEIGHT));
  function toggleSort(column: string) {
    setSort(previous => ({ column, direction: previous?.column === column && previous.direction === 'asc' ? 'desc' : 'asc' }));
    setScrollTop(0);
    if (viewport.current) viewport.current.scrollTop = 0;
  }
  function changeSelection(next: number[]) {
    if (canSelect) onSelectionChange?.(next);
  }
  function resizeColumn(column:string,width:number){
    setWidths(previous=>({...previous,[column]:Math.max(76,Math.min(620,Math.round(width)))}));
  }
  function advanceCell(index:number, field:string, direction:number) {
    const next = columns[columns.indexOf(field)+direction];
    if (next === undefined) return false;
    setNextEdit({index,field:next});
    return true;
  }
  function choose(index: number, event: { shiftKey: boolean; ctrlKey: boolean; metaKey: boolean }, checkbox = false) {
    if (!canSelect) return;
    if (!onSelectionChange) { onSelect?.(index, checkbox || event.shiftKey || event.ctrlKey || event.metaKey); return; }
    const additive = event.ctrlKey || event.metaKey;
    if (event.shiftKey) changeSelection(selectAttributeRange(indices, [...selected], anchor.current, index, additive || checkbox));
    else if (checkbox || additive) changeSelection(selected.has(index) ? [...selected].filter(value => value !== index) : [...selected, index]);
    else changeSelection([index]);
    if (!event.shiftKey || anchor.current === null) anchor.current = index;
  }
  return <section className="gs-attribute-table" aria-label={name + ' 属性表'} style={{ height: tableHeight, minHeight: bounds.min, maxHeight: bounds.max }}>
    <style>{attributeTableCss}</style>
    {onHeightChange && <PanelResize axis="vertical" value={tableHeight} min={bounds.min} max={bounds.max} direction={-1} defaultValue={DEFAULT_PANEL_LAYOUT.tableHeight} onChange={onHeightChange} label="调整属性表高度" />}
    <header>
      <strong>{name} · 属性表</strong>
      <span>{kind === 'raster' ? '栅格图层' : features.length + ' 要素 · ' + columns.length + ' 字段'}</span>
      {kind !== 'raster' && <button type="button" className="gs-attr-hint-toggle" aria-label="快捷键说明" aria-expanded={showHints} title="快捷键与操作说明" onClick={() => setShowHints(v => !v)}>?</button>}
      <button onClick={onClose} aria-label="隐藏属性表">×</button>
    </header>
    {kind === 'raster' ? <p className="gs-muted">栅格没有矢量属性表，请使用波段统计工具。</p> : <>
      {showHints && <div className="gs-attribute-hints" role="note">{onAttributeEdit && '双击编辑 · Enter 保存 · Esc 取消 · Tab / Shift+Tab 连续录入 · '}单击行选取 · Ctrl / ⌘ 增减 · Shift 连续选择 · 点击字段名排序</div>}
      <div className="gs-attribute-actions" role="toolbar" aria-label="属性表要素选择">
        <div role="group" aria-label="选择集">
          <span role="status">已选择 {selected.size} / {features.length}</span>
          <button aria-pressed={selectedOnly} onClick={() => setSelectedOnly(value => !value)}>仅显示选中要素</button>
          {onZoomSelection && <button disabled={!selected.size} onClick={() => onZoomSelection()}>缩放至选中</button>}
          {onSelectionChange && <button disabled={!canSelect || !selected.size} onClick={() => changeSelection([])}>清除选择</button>}
        </div>
        {(onSelectionChange || onQuery || onLocation) && <div role="group" aria-label="选择条件">
          <WorkbenchMenu label="选择" accessibleLabel="批量与条件选择">
            {onSelectionChange && <>
              <button disabled={!canSelect || !features.length || selected.size === features.length} onClick={() => changeSelection(features.map((_, index) => index))}>全选</button>
              <button disabled={!canSelect || !features.length} onClick={() => changeSelection(features.flatMap((_, index) => selected.has(index) ? [] : [index]))}>反选</button>
            </>}
            {(onSelectionChange && (onQuery || onLocation)) && <hr/>}
            {onQuery && <button disabled={selectionDisabled} onClick={onQuery}>按属性选取</button>}
            {onLocation && <button disabled={selectionDisabled} onClick={onLocation}>按位置选取</button>}
          </WorkbenchMenu>
        </div>}
        {(onCalculate || onAttributeEdit) && <div role="group" aria-label="字段与编辑">
          <WorkbenchMenu label="字段与编辑" accessibleLabel="字段计算与属性编辑">
            {onCalculate && <button disabled={selectionDisabled||attributeBusy} onClick={onCalculate}>字段计算器 / 新增字段</button>}
            {onAttributeEdit && <>
              <button disabled={selectionDisabled||attributeBusy} aria-expanded={manageFields} onClick={()=>setManageFields(value=>!value)}>管理字段</button>
              <hr/>
              <button disabled={selectionDisabled||attributeBusy||!editHistory?.can_undo} title={editHistory?.undo_label||''} onClick={()=>void onAttributeEdit({operation:'undo'}).catch(()=>{})}>撤销属性修改</button>
              <button disabled={selectionDisabled||attributeBusy||!editHistory?.can_redo} title={editHistory?.redo_label||''} onClick={()=>void onAttributeEdit({operation:'redo'}).catch(()=>{})}>重做属性修改</button>
            </>}
          </WorkbenchMenu>
        </div>}
        {(onExport || onAnalyze) && <div role="group" aria-label="选择集操作">
          <WorkbenchMenu label="选中操作" accessibleLabel="导出或分析选中要素">
            {onExport && <button disabled={selectionDisabled||!selected.size||!canSnapshot} onClick={onExport}>导出选中要素</button>}
            {onAnalyze && <button disabled={selectionDisabled||!selected.size||!canSnapshot} onClick={onAnalyze}>仅分析选中要素</button>}
          </WorkbenchMenu>
        </div>}
        {selectionDisabled && <small>编辑期间锁定选择，保存或取消编辑后可重新选择</small>}
      </div>
      {manageFields&&onAttributeEdit&&<div className="gs-field-manager" role="group" aria-label="字段管理">
        <label>字段<select aria-label="管理的字段" disabled={attributeBusy||selectionDisabled} value={field} onChange={e=>{setManagedField(e.target.value);setRenamed('');}}>{columns.map(name=><option key={name}>{name}</option>)}</select></label>
        <label>新名称<input aria-label="字段新名称" disabled={attributeBusy||selectionDisabled} value={renamed} maxLength={100} onChange={e=>setRenamed(e.target.value)}/></label>
        <button disabled={attributeBusy||selectionDisabled||!field||!renamed.trim()||columns.includes(renamed)} onClick={()=>void editField('rename')}>重命名字段</button>
        <button disabled={attributeBusy||selectionDisabled||!field} onClick={()=>void editField('delete')}>删除字段</button><small>作用于整层；删除字段会清除引用它的专题样式，可撤销。</small>
      </div>}
      {(attributeError||fieldError)&&<p className="gs-error" role="alert">{attributeError||fieldError}</p>}
      <div className="gs-attribute-viewport" ref={viewport} onScroll={event => setScrollTop(event.currentTarget.scrollTop)}>
        <table aria-rowcount={indices.length + 1}><colgroup><col style={{ width: 76 }} />{columns.map(column => <col key={column} style={{ width: widths[column]??defaultWidths[column] }} />)}</colgroup>
          <thead><tr><th scope="col">{onSelectionChange && <input ref={selectAll} type="checkbox" aria-label="选择表中全部要素" disabled={!canSelect || !indices.length} checked={allSelected} onChange={() => changeSelection(allSelected ? [...selected].filter(index => !indices.includes(index)) : [...new Set([...selected, ...indices])])} />}序号</th>{columns.map(column => <th scope="col" key={column} aria-sort={sort?.column === column ? sort.direction === 'asc' ? 'ascending' : 'descending' : 'none'}><button onClick={() => toggleSort(column)} title={'按 ' + column + ' 排序'}>{column} {sort?.column === column ? sort.direction === 'asc' ? '↑' : '↓' : '↕'}</button>
            <span className="gs-column-resize" role="separator" aria-orientation="vertical" aria-label={'调整列宽 '+column} tabIndex={0}
              aria-valuemin={76} aria-valuemax={620} aria-valuenow={widths[column]??defaultWidths[column]}
              onPointerDown={event=>{
                if(event.button!==0)return;
                columnDrag.current={column,pointer:event.pointerId,x:event.clientX,width:widths[column]??defaultWidths[column]};
                event.currentTarget.setPointerCapture?.(event.pointerId);
                event.preventDefault();
              }}
              onPointerMove={event=>{const drag=columnDrag.current;if(drag?.pointer===event.pointerId)resizeColumn(drag.column,drag.width+event.clientX-drag.x);}}
              onLostPointerCapture={()=>{columnDrag.current=null;}}
              onKeyDown={event=>{
                const delta=event.key==='ArrowRight'?10:event.key==='ArrowLeft'?-10:0;
                if(delta){event.preventDefault();resizeColumn(column,(widths[column]??defaultWidths[column])+delta);}
              }}/>
          </th>)}</tr></thead>
          <tbody>
            {range.before > 0 && <tr aria-hidden="true" className="gs-attribute-spacer"><td colSpan={columns.length + 1} style={{ height: range.before }} /></tr>}
            {indices.slice(range.start, range.end).map((index: number, offset: number) => <tr key={index} aria-selected={selected.has(index)} aria-rowindex={range.start + offset + 2} onClick={event => choose(index, event)}><td>{(onSelect || onSelectionChange) && <input aria-label={'选择要素 ' + (index + 1)} type="checkbox" disabled={!canSelect} checked={selected.has(index)} onChange={() => {}} onClick={event => { event.stopPropagation(); choose(index, event, true); }} />}<button disabled={!canSelect} aria-label={'选取原始要素 ' + (index + 1)} onClick={event => { event.stopPropagation(); choose(index, event); }} onDoubleClick={event=>{event.stopPropagation();onZoomSelection?.(index);}}>{index + 1}</button></td>{columns.map(column => <AttributeCell key={column} value={attributeValue(features[index],column)} index={index} field={column} resourceKey={resourceKey} disabled={selectionDisabled||attributeBusy} selected={selected.has(index)} onEdit={onAttributeEdit} advance={advanceCell} focusRequest={nextEdit?.index===index&&nextEdit.field===column?nextEdit:null} onFocusRequestHandled={()=>setNextEdit(null)}/>)}</tr>)}
            {range.after > 0 && <tr aria-hidden="true" className="gs-attribute-spacer"><td colSpan={columns.length + 1} style={{ height: range.after }} /></tr>}
          </tbody>
        </table>
        {!indices.length && <p className="gs-muted">{features.length ? '当前没有选中的要素。点击“仅显示选中要素”可返回全部记录。' : '图层没有要素。'}</p>}
      </div>
    </>}
  </section>;
}
