import {SpectralPicker} from './SpectralPicker';
import {OpacityControl} from './OpacityControl';
import React,{useEffect,useState} from "react";
import {RASTER_PALETTES,rasterBands,rasterDisplayDefaults,rasterDisplayError,rasterManualRange} from "./rasterStyle.mjs";
import css from "./raster-style.css";
import type {RasterDisplay} from '../contracts.generated.ts';
export type {RasterDisplay} from '../contracts.generated.ts';
type Props={descriptor:any;value?:RasterDisplay|null;opacity:number;onChange:(patch:{raster?:RasterDisplay|null;opacity?:number})=>void};
export function RasterStyleEditor({descriptor,value,opacity,onChange}:Props) {
 const bands=rasterBands(descriptor),[error,setError]=useState("");
 const sourceColors=!descriptor?.role||['generic','enhanced'].includes(descriptor.role);
 const [lower,setLower]=useState(String(value?.minimum??"")),[upper,setUpper]=useState(String(value?.maximum??""));
 useEffect(()=>{setLower(String(value?.minimum??""));setUpper(String(value?.maximum??""));setError("");},[value?.minimum,value?.maximum,descriptor?.id]);
 function update(patch:Partial<RasterDisplay>){const next={...(value||rasterDisplayDefaults(descriptor)),...patch};const message=rasterDisplayError(next,descriptor);setError(message);if(!message)onChange({raster:next as RasterDisplay});}
 function mode(next:string){if(next==="original"){setError("");onChange({raster:null});return;}try{const display={...(value||rasterDisplayDefaults(descriptor,next)),mode:next};const message=rasterDisplayError(display,descriptor);setError(message);if(!message)onChange({raster:display as RasterDisplay});}catch(e:any){setError(e.message);}}
 function range(){if(!value||lower.trim()===""||upper.trim()===""){setError("请填写拉伸上下限");return;}update({minimum:Number(lower),maximum:Number(upper)});}
 function bandSelect(label:string,key:"band"|"red"|"green"|"blue"){return <label><span>{label}</span><select aria-label={label} value={value?.[key]||1} onChange={e=>update({[key]:Number(e.target.value)})}>{bands.map(band=><option key={band.index} value={band.index}>{band.label}</option>)}</select></label>;}
 return <div className="gs-raster-style"><style>{css}</style><h2>栅格显示</h2>
  <p className="gs-muted">{descriptor?.count} 个波段 · 显示设置保存到工程，源像元值保持不变。</p>
  {descriptor?.provenance?.spectral&&descriptor.count>=3&&<SpectralPicker info={descriptor.provenance.spectral} value={value} onChange={raster=>onChange({raster})}/>}
  <label><span>显示模式</span><select aria-label="栅格显示模式" value={value?.mode||"original"} onChange={e=>mode(e.target.value)}><option value="original">{sourceColors?'原始波段':'原成果样式'}</option><option value="single">单波段</option><option value="rgb" disabled={bands.length<3}>RGB 组合</option></select></label>
  {value&&<>{value.mode==="single"?<>{bandSelect("显示波段","band")}<label><span>色带</span><select aria-label="栅格色带" value={value.palette} onChange={e=>update({palette:e.target.value as RasterDisplay['palette']})}>{RASTER_PALETTES.map(item=><option key={item.value} value={item.value}>{item.label}</option>)}</select></label></>:<>{bandSelect("红色通道","red")}{bandSelect("绿色通道","green")}{bandSelect("蓝色通道","blue")}</>}
   <label><span>拉伸</span><select aria-label="栅格拉伸" value={value.stretch} onChange={e=>{const stretch=e.target.value as RasterDisplay["stretch"];update({stretch,...(stretch==="manual"?rasterManualRange(descriptor,value):{})});}}><option value="minmax">最小 — 最大值</option><option value="percentile">2% — 98% 分位数</option><option value="manual">手动范围</option></select></label>
   {value.stretch==="manual"&&<div className="gs-raster-range"><label><span>下限</span><input type="number" aria-label="栅格拉伸下限" value={lower} onChange={e=>setLower(e.target.value)}/></label><label><span>上限</span><input type="number" aria-label="栅格拉伸上限" value={upper} onChange={e=>setUpper(e.target.value)}/></label><button onClick={range}>应用范围</button></div>}
   <label><span>Gamma</span><input type="number" aria-label="栅格Gamma" min="0.1" max="5" step="0.1" value={value.gamma} onChange={e=>{if(e.target.value)update({gamma:Number(e.target.value)});}}/></label>
   <p className="gs-muted">拉伸使用波段尺度与偏移校准后的有效值；RGB 自动拉伸逐通道计算，手动范围应用于三个通道。NoData 保持透明。预览统计使用最多 512 × 512 的采样。</p>
  </>}
  <OpacityControl kind="栅格" opacity={opacity} onChange={opacity=>onChange({opacity})}/>
  {!value&&<p className="gs-muted">按源影像的颜色波段或分析成果的配色显示。</p>}
  {error&&<p className="gs-error" role="alert">{error}</p>}
 </div>;
}
