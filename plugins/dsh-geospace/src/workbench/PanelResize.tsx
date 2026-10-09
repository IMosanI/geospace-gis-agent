import React, { useEffect, useRef, useState } from 'react';
import { clampPanelSize, panelBounds, panelKeyboardSize, panelPointerSize } from './panelLayout.mjs';

type Props = { axis: 'horizontal' | 'vertical'; value: number; min: number; max: number; onChange: (value: number) => void; label: string; direction?: 1 | -1; defaultValue?: number };
export function PanelResize({ axis, value, min, max, onChange, label, direction = 1, defaultValue }: Props) {
  const element = useRef<HTMLDivElement>(null), initialSize = useRef(value), drag = useRef<{ pointerId: number; coordinate: number; value: number; direction: number } | null>(null);
  const [dragging, setDragging] = useState(false), bounds = panelBounds(min, max), size = clampPanelSize(value, min, max);
  useEffect(() => () => {
    const current = drag.current; drag.current = null;
    if (current && element.current?.hasPointerCapture(current.pointerId)) element.current.releasePointerCapture(current.pointerId);
  }, []);
  function finish(event: React.PointerEvent<HTMLDivElement>) {
    if (drag.current?.pointerId !== event.pointerId) return;
    drag.current = null; setDragging(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  }
  return <div ref={element} className={'gs-panel-resize gs-panel-resize-' + (axis === 'horizontal' ? 'x' : 'y') + (dragging ? ' gs-resizing' : '')} role="separator" tabIndex={0}
    aria-label={label} aria-orientation={axis === 'horizontal' ? 'vertical' : 'horizontal'} aria-valuemin={bounds.min} aria-valuemax={bounds.max} aria-valuenow={size} aria-valuetext={size + ' 像素'}
    title={label + '：拖动或使用方向键；Shift 加速，Home / End 到边界，双击恢复默认'}
    onPointerDown={event => {
      if (event.button !== 0 || drag.current) return;
      event.preventDefault(); event.currentTarget.focus(); event.currentTarget.setPointerCapture(event.pointerId);
      drag.current = { pointerId: event.pointerId, coordinate: axis === 'horizontal' ? event.clientX : event.clientY, value: size, direction }; setDragging(true);
    }}
    onPointerMove={event => {
      const current = drag.current; if (!current || current.pointerId !== event.pointerId) return;
      const coordinate = axis === 'horizontal' ? event.clientX : event.clientY;
      onChange(panelPointerSize(current.value, coordinate - current.coordinate, min, max, current.direction));
    }}
    onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={() => { drag.current = null; setDragging(false); }}
    onKeyDown={event => {
      const next = panelKeyboardSize(size, event.key, { axis, min, max, direction, shiftKey: event.shiftKey });
      if (next === null) return; event.preventDefault(); onChange(next);
    }}
    onDoubleClick={() => onChange(clampPanelSize(defaultValue ?? initialSize.current, min, max))} />;
}
