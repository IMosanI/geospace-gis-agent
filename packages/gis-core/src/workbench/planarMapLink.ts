import Map from 'ol/Map.js';
import View from 'ol/View.js';
import {transformExtent} from 'ol/proj.js';
import type {LinkExtent, MapLinkCanvas, MapLinkSample} from './MapLinkPort';

function ordered(a:number[]) {return a.length===4 && a.every(Number.isFinite) && a[2]>a[0] && a[3]>a[1];}
function geographic(a:number[],selection=false):a is LinkExtent {
  const valid=selection?a.length===4&&a.every(Number.isFinite)&&a[2]>=a[0]&&a[3]>=a[1]:ordered(a);
  return valid && a[0]>=-180 && a[2]<=180 && a[1]>=-90 && a[3]<=90 && a[2]-a[0]<180;
}
function inArea(box:number[],area:number[]|null|undefined) {
  if(!area)return true;
  return box[1]>=area[1] && box[3]<=area[3] && (area[0]<=area[2] ? box[0]>=area[0]&&box[2]<=area[2] : box[0]>=area[0]||box[2]<=area[2]);
}
const invalid = '范围跨越日期变更线、超出坐标系适用区或过大。请先放大到局部二维区域。';
const stamp = (v:View)=>[...(v.getCenter()||[]),v.getResolution(),v.getRotation()].join('/');

export function planarMapLink(map:Map, opts:{live:()=>boolean; selection:()=>{bounds:number[];count:number}|null}) {
  let original:View|null=null, temporary:View|null=null, restored:string|null=null;
  const element=map.getTargetElement(), listeners=new Set<()=>void>();
  function size() {
    const size=map.getSize();
    if(!opts.live()||!size?.[0]||!size[1]||!element.clientWidth||!element.clientHeight)
      throw new Error('当前二维图面尚不可用。');
    return size;
  }
  function sample(kind:MapLinkSample['kind']):MapLinkSample {
    const pixels=size(), view=map.getView(), proj=view.getProjection();
    if(temporary)throw new Error('跟随端不能同时广播。');
    let extent = view.calculateExtent(pixels), count:number|undefined;
    if(kind==='selection') {
      const s=opts.selection();
      if(!s||!s.count)throw new Error('请在此二维图面选中可见、已加载的要素，再共享所选范围。');
      count=s.count;extent=s.bounds.slice();
      // Send the actual envelope even when one/both axes are zero. Independent
      // of map zoom, the GIS service alone applies the documented display padding.
    }
    const bounds = transformExtent(extent,proj,'EPSG:4326',16);
    if(!geographic(bounds,kind==='selection')||!inArea(bounds,proj.getWorldExtent()))throw new Error(invalid);
    return {kind,view:{crs:'OGC:CRS84',extent:bounds},...(count===undefined?{}:{selection_count:count})};
  }
  function follow(bbox:LinkExtent) {
    const pixels=size(), view=map.getView(), proj=view.getProjection();
    if(!geographic(bbox))throw new Error(invalid);
    const world=proj.getWorldExtent();
    if(!inArea(bbox,world))throw new Error(invalid);
    const bounds=transformExtent(bbox,'EPSG:4326',proj,16);
    if(!ordered(bounds))throw new Error(invalid);
    if(!temporary){
      original=view; original.cancelAnimations(); restored=null;
      temporary=new View({projection:proj,center:view.getCenter(),resolution:view.getResolution(),rotation:0,multiWorld:true,minZoom:0,maxZoom:24});
      element.dataset.mapLinkFollow='true'; map.setView(temporary);
    }
    temporary.fit(bounds,{size:pixels,padding:[0,0,0,0],duration:undefined,maxZoom:23});
    map.renderSync();
  }
  function restore() {
    if(!temporary||!original)return;
    try {
      // OL may dispatch moveend during rendering OR on a later frame. Keep the
      // original camera stamp so that a late restoration event never autosaves.
      if(map.getView()===temporary){
        restored=stamp(original); map.setView(original); map.renderSync();
        restored=stamp(original);
      }
    } finally {delete element.dataset.mapLinkFollow;temporary=null;original=null;}
  }
  const canvas:MapLinkCanvas={sample,follow,restore,following:()=>!!temporary,watch(listener:()=>void) {
    listeners.add(listener);map.on('moveend',listener);return ()=>{listeners.delete(listener);map.un('moveend',listener);};
  }};
  return {canvas,selectionChanged:()=>listeners.forEach(fn=>fn()),suppressMoveEnd() {
    if(temporary)return true;
    if(restored!==null&&restored===stamp(map.getView()))return true;
    restored=null;return false;
  }};
}
