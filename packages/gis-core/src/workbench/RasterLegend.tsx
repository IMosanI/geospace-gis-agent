import React from 'react';

export type RasterLegendData = {minimum:number; maximum:number; gamma:number; colors:number[][]};

export function RasterLegend({data, descriptor, band}: {data:RasterLegendData; descriptor:any; band:number}) {
  const {minimum,maximum,gamma,colors}=data;
  if (![minimum,maximum,gamma].every(Number.isFinite) || minimum>maximum || gamma<=0 || !Array.isArray(colors)||colors.length<2) return null;
  const rgb=(color:number[])=>`rgb(${color.join(',')})`;
  const colorAt=(value:number)=>{
    const fraction=maximum===minimum ? 0.5 : Math.max(0,Math.min(1,(value-minimum)/(maximum-minimum)));
    const position=Math.pow(fraction,1/gamma)*(colors.length-1);
    const index=Math.min(Math.floor(position),colors.length-2);
    return rgb(colors[index].map((channel,i)=>Math.round(channel+(colors[index+1][i]-channel)*(position-index))));
  };
  const unit=descriptor?.bands?.find((item:any)=>item.index===band)?.unit;
  const label=(value:number)=>new Intl.NumberFormat('zh-CN',{maximumSignificantDigits:6}).format(value);
  const provenance=descriptor?.provenance?.operation;
  const rows=band===1&&provenance?.operation==='jenks'?provenance.report?.rows:null;
  if(Array.isArray(rows)&&rows.length)return <div className="gs-vector-legend compact" aria-label="分级栅格图例">
    {rows.map(row=><div key={row.class}><span style={{background:colorAt(row.class)}}/><span>{row.class} · {label(row.lower)} – {label(row.upper)}</span></div>)}
  </div>;
  const gradient=Array.from({length:33},(_,index)=>colorAt(minimum+(maximum-minimum)*index/32)).join(',');
  return <div className="gs-raster-legend" aria-label="单波段栅格图例">
    <div className="gs-palette-preview" style={{background:`linear-gradient(to right,${gradient})`}}/>
    <div><span>{label(minimum)}</span><span>{label(maximum)} {unit}</span></div>
  </div>;
}
