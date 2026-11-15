import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ATTRIBUTE_HEADER_HEIGHT, attributeFeatures, attributeColumns, attributeValue, attributeVirtualRange, formatAttribute, sortAttributeIndices } from './attributeTable.mjs';
import attributeTableCss from './attribute-table.css';
import { PanelResize } from './PanelResize';
import { clampPanelSize, DEFAULT_PANEL_LAYOUT, PANEL_LIMITS, panelBounds } from './panelLayout.mjs';

export function AttributeTable({ name, geojson, kind, onClose, height = DEFAULT_PANEL_LAYOUT.tableHeight, maxHeight = PANEL_LIMITS.tableHeight.max, onHeightChange, selectedIndices=[],onSelect }: { selectedIndices?:number[];onSelect?:(index:number,additive:boolean)=>void; name: string; geojson: any; kind: 'vector' | 'raster'; onClose: () => void; height?: number; maxHeight?: number; onHeightChange?: (height: number) => void }) {
  const features = useMemo(() => attributeFeatures(geojson), [geojson]);
  const columns = useMemo(() => attributeColumns(features), [features]);
  const [sort, setSort] = useState<{ column: string; direction: 'asc' | 'desc' } | null>(null);
  const [scrollTop, setScrollTop] = useState(0), [viewportHeight, setViewportHeight] = useState(160);
  const bounds = panelBounds(PANEL_LIMITS.tableHeight.min, maxHeight), tableHeight = clampPanelSize(height, bounds.min, bounds.max, DEFAULT_PANEL_LAYOUT.tableHeight);
  const viewport = useRef<HTMLDivElement>(null);
  const indices = useMemo(() => sortAttributeIndices(features, sort?.column, sort?.direction), [features, sort]);
  useEffect(() => {
    setSort(null); setScrollTop(0);
    if (viewport.current) viewport.current.scrollTop = 0;
  }, [geojson, kind]);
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
  return <section className="gs-attribute-table" aria-label={name + ' 属性表'} style={{ height: tableHeight, minHeight: bounds.min, maxHeight: bounds.max }}>
    <style>{attributeTableCss}</style>
    {onHeightChange && <PanelResize axis="vertical" value={tableHeight} min={bounds.min} max={bounds.max} direction={-1} defaultValue={DEFAULT_PANEL_LAYOUT.tableHeight} onChange={onHeightChange} label="调整属性表高度" />}
    <header><strong>{name} · 属性表</strong><span>{kind === 'raster' ? '栅格图层' : features.length + ' 个要素 · ' + columns.length + ' 个字段'}</span><button onClick={onClose} aria-label="隐藏属性表">×</button></header>
    {kind === 'raster' ? <p className="gs-muted">栅格没有矢量属性表，请使用波段统计工具。</p> : <>
      <div className="gs-attribute-viewport" ref={viewport} onScroll={event => setScrollTop(event.currentTarget.scrollTop)}>
        <table aria-rowcount={features.length + 1}><colgroup><col style={{ width: 90 }} />{columns.map(column => <col key={column} style={{ width: 180 }} />)}</colgroup>
          <thead><tr><th scope="col">原始序号</th>{columns.map(column => <th scope="col" key={column} aria-sort={sort?.column === column ? sort.direction === 'asc' ? 'ascending' : 'descending' : 'none'}><button onClick={() => toggleSort(column)} title={'按 ' + column + ' 排序'}>{column} {sort?.column === column ? sort.direction === 'asc' ? '↑' : '↓' : '↕'}</button></th>)}</tr></thead>
          <tbody>
            {range.before > 0 && <tr aria-hidden="true" className="gs-attribute-spacer"><td colSpan={columns.length + 1} style={{ height: range.before }} /></tr>}
            {indices.slice(range.start, range.end).map((index: number, offset: number) => <tr key={index} aria-selected={selectedIndices.includes(index)} style={selectedIndices.includes(index)?{background:'rgba(0,190,220,0.18)'}:undefined} aria-rowindex={range.start + offset + 2}><td>{onSelect&&<input aria-label={'选择要素 '+(index+1)} type="checkbox" checked={selectedIndices.includes(index)} onChange={()=>onSelect(index,true)}/>}<button disabled={!onSelect} onClick={e=>onSelect?.(index,e.shiftKey)}>{index + 1}</button></td>{columns.map(column => { const text = formatAttribute(attributeValue(features[index], column)); return <td key={column} title={text}>{text}</td>; })}</tr>)}
            {range.after > 0 && <tr aria-hidden="true" className="gs-attribute-spacer"><td colSpan={columns.length + 1} style={{ height: range.after }} /></tr>}
          </tbody>
        </table>
        {!features.length && <p className="gs-muted">图层没有要素。</p>}
      </div>
      <footer>点击字段名切换升序 / 降序 · 空值排在末尾 · 序号对应原始要素顺序</footer>
    </>}
  </section>;
}
