import React, {useEffect, useId, useState} from 'react';

/** UI percentages; the persisted renderer contract remains opacity in [0, 1]. */
export function OpacityControl({opacity, onChange, kind}: {opacity: number; onChange: (value: number) => void; kind: string}) {
  const percent = Math.round(opacity * 100), hint = useId();
  const [text, setText] = useState(String(percent));
  useEffect(() => {setText(String(percent));}, [percent]);
  function change(value: string) {
    setText(value);
    if (value.trim() !== '' && Number.isFinite(Number(value)) && Number(value) >= 0 && Number(value) <= 100) onChange(Number(value) / 100);
  }
  return <div className="gs-opacity-control">
    <label><span>不透明度</span><span className="gs-opacity-number"><input aria-label={kind+'不透明度百分比'} aria-describedby={hint} type="number" min="0" max="100" step="1" value={text} onChange={event=>change(event.target.value)} onBlur={()=>setText(String(percent))}/><span>%</span></span></label>
    <input aria-label={kind+'不透明度'} aria-describedby={hint} aria-valuetext={percent+'%'} type="range" min="0" max="100" step="1" value={percent} onChange={event=>{setText(event.target.value);onChange(Number(event.target.value)/100);}}/>
    <small id={hint}>0% 完全透明 · 100% 完全不透明</small>
  </div>;
}
