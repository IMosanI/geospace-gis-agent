export const RASTER_PALETTES = Object.freeze([
  {value:"gray",label:"灰度"},
  {value:"viridis",label:"Viridis"},
  {value:"terrain",label:"地形"},
  {value:"heat",label:"热力"},
  {value:"blue-red",label:"蓝 — 红"},
]);
export function rasterBands(descriptor) {
  const count = Number.isInteger(descriptor?.count) ? descriptor.count : descriptor?.bands?.length || 0;
  return Array.from({length:Math.max(0,Math.min(16,count))},(_,index)=>{
    const band=descriptor?.bands?.find(item=>item.index===index+1);
    return {index:index+1,label:(index+1)+" · "+(band?.name||"波段 "+(index+1))+(band?.unit?" ("+band.unit+")":""),minimum:band?.minimum,maximum:band?.maximum,unit:band?.unit,scale:band?.scale,offset:band?.offset};
  });
}
export function rasterDisplayDefaults(descriptor,mode="single") {
  const count=rasterBands(descriptor).length;
  if(!count)throw new Error("栅格没有可显示波段");
  if(mode==="rgb"&&count<3)throw new Error("RGB 显示需要至少三个波段");
  const [red=1,green=Math.min(2,count),blue=Math.min(3,count)]=descriptor?.provenance?.spectral?.rgb||[];
  return {mode,band:1,red,green,blue,palette:"gray",stretch:"minmax",minimum:null,maximum:null,gamma:1};
}
export function rasterManualRange(descriptor,display) {
  const band=rasterBands(descriptor).find(item=>item.index===(display.mode==="rgb"?display.red:display.band));
  const low=Number.isFinite(band?.minimum)?band.minimum:0;
  const high=Number.isFinite(band?.maximum)&&band.maximum>low?band.maximum:low+1;
  return {minimum:low,maximum:high};
}
export function rasterDisplayError(value,descriptor) {
  if(value==null)return "";
  const count=rasterBands(descriptor).length;
  if(!["single","rgb"].includes(value.mode))return "请选择有效的显示模式";
  if(value.mode==="rgb"&&count<3)return "RGB 显示需要至少三个波段";
  const indices=value.mode==="single"?[value.band]:[value.red,value.green,value.blue];
  if(indices.some(index=>!Number.isInteger(index)||index<1||index>count))return "显示波段超出源数据波段数";
  if(!RASTER_PALETTES.some(item=>item.value===value.palette))return "请选择有效的色带";
  if(!["minmax","percentile","manual"].includes(value.stretch))return "请选择有效的拉伸方式";
  if(!Number.isFinite(value.gamma)||value.gamma<0.1||value.gamma>5)return "Gamma 必须介于 0.1 与 5 之间";
  if(value.stretch==="manual"&&(!Number.isFinite(value.minimum)||!Number.isFinite(value.maximum)||value.minimum>=value.maximum))return "拉伸下限必须小于上限，并使用波段校准后的单位";
  return "";
}
