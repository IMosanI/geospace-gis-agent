import {CrsName} from './crsNames';
import React from 'react';
import {api,download,downloadLayerTiff,type Content,type Layer,type Project} from './api';
import {arrange,counts} from './mapWorkspace.mjs';
import {rasterDisplayDefaults} from './rasterStyle.mjs';
import type {PaneManager} from './useMapWorkspace';
import type {MapWorkspace,PaneLayer} from '../contracts.generated';

export type PaneTools={
 visibility?:(values:Record<string,boolean>)=>void;manager:PaneManager;project:Project;all:boolean;setAll:(v:boolean)=>void;ids:string[];
 focus:(ids:string[])=>void;globe:boolean;refresh:(id:string)=>Promise<void>;failure:(e:any)=>void;
};
const sizes=['single','single','columns','main','grid'] as const;
export function PaneActions({tools:t,contents}:{tools:PaneTools;contents:Record<string,Content>}){
 const {manager:m,project,ids}=t,ws=m.workspace,p=m.active;
 const layer=project.layers.find(l=>l.id===ids[0]),desc=layer&&contents[layer.id]?.descriptor;
 const provenance=desc?.provenance,roles=provenance?.spectral?.roles;
 const source=provenance?.projected_crs||provenance?.source_crs||desc?.crs;
 const view=p?.view||project.view;
 const displayCrs=view.mode==='3d'?'EPSG:4326':view.crs;
 const entries=ids.map(layer_id=>({layer_id,visible:true,style_override:null}));
 function add(id:string){
   m.update(v=>({...v,panes:v.panes.map(q=>q.id!==id?q:{...q,fit_mode:'auto',layers:[
     ...entries.filter(e=>!q.layers.some(l=>l.layer_id===e.layer_id)),
     ...q.layers.map(l=>ids.includes(l.layer_id)?{...l,visible:true}:l)
   ]})}));
 }
 function compare(mode:'layers'|'camera'|'rgb'|'new'|'four'){
   if(!layer)return;
   if(mode!=='new'&&ws&&ws.panes.length>1&&!window.confirm('使用所选图层重新配置对比图面？原始工程图层仍会保留。'))return;
   m.update(v=>{
     const active=v.panes.find(q=>q.id===v.active_pane_id)!;
     const n=mode==='new'?v.panes.length+1:mode==='layers'?ids.length:mode==='four'?4:2;
     const next=arrange(v,sizes[n]) as MapWorkspace;
     return {...next,active_pane_id:mode==='new'?next.panes[n-1].id:next.active_pane_id,link:mode==='rgb'?'scale':next.link,panes:next.panes.map((q,i)=>{
       if(i>=n||mode==='new'&&i!==n-1)return q;
       const entry:PaneLayer={...(mode==='layers'?entries[i]:entries[0])};
       const data=project.layers.find(l=>l.id===entry.layer_id)!;
       const view={...active.view};
       if(mode==='camera'||mode==='four'){
         view.mode=(i===n-1&&t.globe)?'3d':'2d';view.pitch=view.mode==='3d'?50:0;
       }
       if((mode==='rgb'||mode==='four')&&roles?.nir&&roles.red&&roles.green&&roles.blue&&i<3){
         const rgb=rasterDisplayDefaults(desc,'rgb');
         const raster=i===2?{...rgb,mode:'single' as const,band:roles.nir}:
           {...rgb,mode:'rgb' as const,red:i?roles.nir:roles.red,green:i?roles.red:roles.green,blue:i?roles.green:roles.blue};
         entry.style_override={...data.style,raster:raster as Layer['style']['raster']};
       }
       return {...q,view,fit_mode:'auto',layers:[entry],name:(mode==='rgb'?['真彩色','标准假彩色'][i]:data.name+' · '+(i+1)).slice(0,200)};
     })};
   });
   t.setAll(false);
 }
 function group(index:number){
   const name=index===-1?window.prompt('新建图层组')?.trim():null;
   if(index===-1&&!name)return;
   if(name&&(name.includes('/')||name.length>200||ws?.groups.some(g=>g.name===name))){
     window.alert('分组名称需唯一且不含斜杠，最多 200 字。请用组旁的加号创建子组。');return;
   }
   m.update(v=>{
     const groups=v.groups.map((g,i)=>({...g,members:g.members.filter(k=>!ids.includes(k)).concat(i===index?ids:[])}));
     if(name)groups.push({name:name.slice(0,200),members:ids,collapsed:false});
     return {...v,groups};
   });
 }
 async function duplicate(){
   if(!layer)return;
   await m.flush();
   await api('POST','/v1/projects/'+project.id+'/layers',{name:(layer.name+' 副本').slice(0,200),resource:layer.resource,style:layer.style});
   await t.refresh(project.id);
 }
 return <div className="gs-pane-actions">
   {ws&&<div><button aria-pressed={!t.all} onClick={()=>t.setAll(false)}>当前图面</button><button aria-pressed={t.all} onClick={()=>t.setAll(true)}>全部图层</button></div>}
   {layer&&<>
    <small>{ids.length>1?'已选 '+ids.length+' 层':<>{source&&<CrsName code={source}/>}{source&&source!==displayCrs&&<> · 动态投影至 <CrsName code={displayCrs}/></>}</>}</small>
    <div>
     {provenance?.kind==='uploaded_file'&&!provenance.package_import&&<button onClick={()=>{
       if(provenance.original_managed===true||provenance.storage==='managed_original_tiff'){
         downloadLayerTiff(project.id,layer.id,provenance.filename,'original');
         return;
       }
       const id=provenance.original_id||desc.id;
       void download('/v1/files/imports/'+id+'/original',provenance.filename).catch(t.failure);
     }}>下载原件</button>}
     {ids.length>1?<><button onClick={()=>t.focus(ids)}>定位所选</button><button onClick={()=>(t.visibility??m.visibility)(Object.fromEntries(ids.map(id=>[id,true])))}>显示</button><button onClick={()=>(t.visibility??m.visibility)(Object.fromEntries(ids.map(id=>[id,false])))}>隐藏</button></>:null}
     <select aria-label="图层对比与管理" value="" onChange={e=>{
        const action=e.target.value;
        if(action==='duplicate')void duplicate().catch(t.failure);
        else if(action==='detach')m.patch(p=>({...p,layers:p.layers.filter(l=>!ids.includes(l.layer_id))}));
        else if(action==='share')m.update(v=>{
          const row=p?.layers.find(e=>e.layer_id===layer.id);
          return {...v,panes:v.panes.map(q=>({...q,layers:q.layers.map(e=>e.layer_id===layer.id?{...e,style_override:row?.style_override||layer.style}:e)}))};
        });
        else if(action.startsWith('add:'))add(action.slice(4));
        else if(action.startsWith('group:'))group(Number(action.slice(6)));
        else if(action)compare(action as Parameters<typeof compare>[0]);
     }}>
      <option value="">图层对比与管理…</option>
      {ids.length===1?<><option value="new" disabled={ws?.panes.length===4}>在新图面中打开</option>
       {t.globe&&<option value="camera">二维 / 三维对比</option>}
       {roles?.nir&&roles.red&&roles.green&&roles.blue&&<option value="rgb">真彩色 / 假彩色</option>}
       <option value="four">四图面对比</option><option value="duplicate">复制图层</option>
       {ws&&<option value="share">样式应用到全部图面</option>}</>:<option disabled={ids.length>4} value="layers">多图层分别预览（最多四层）</option>}
      {ws?.panes.slice(0,counts[ws.layout]).map(q=><option key={q.id} value={'add:'+q.id}>添加到 {q.name}</option>)}
      {ws&&<option value="detach">移出当前图面</option>}
      <option value="group:-1">新建分组…</option>
      {ws?.groups.map((g,i)=><option key={i} value={'group:'+i}>移入 {g.name}</option>)}
      {!!ws?.groups.length&&<option value="group:-2">取消分组</option>}
     </select>
     {provenance?.projected_crs&&!provenance.package_import&&<button onClick={()=>download('/v1/files/imports/'+desc.id+'/projected',layer.name+'.gpkg').catch(t.failure)}>下载投影副本</button>}
     {provenance?.storage==='managed_original_tiff'&&(!provenance.declared_source_crs||provenance.source_crs_override)&&<button title="保留原始像元和网格，写入当前坐标系" onClick={()=>downloadLayerTiff(project.id,layer.id,layer.name+'-已定义坐标系.tif')}>导出已校正 GeoTIFF</button>}
     {provenance?.original_id&&<button onClick={()=>download('/v1/projects/'+project.id+'/layers/'+layer.id+'/content',layer.name+'.tif').catch(t.failure)}>下载投影副本</button>}
    </div>
   </>}
 </div>;
}
