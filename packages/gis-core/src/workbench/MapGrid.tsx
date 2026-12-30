import {CrsName} from './crsNames';
import React,{useEffect,useRef,useState} from 'react';
import {MapPane} from './MapPane';
import type {MapPaneProps} from './MapPaneProps';
import type {MapFrame,MapWorkspace} from '../contracts.generated';
import type {PaneManager} from './useMapWorkspace';
import {api} from './api';
import {previewPool,paneContent,counts,extentOf,resizeZoom,visibleLayers,moveCamera} from './mapWorkspace.mjs';
import {WorkbenchMenu} from './WorkbenchMenu';
import gridCss from './mapGrid.css';

const layouts={single:'单图面',columns:'左右双图',rows:'上下双图',main:'一主两副',grid:'四宫格'} as const;
const links={none:'独立浏览',center:'中心联动',scale:'范围联动',camera:'相机联动'};
function ReturnToSingle({manager,locked}:{manager:PaneManager;locked:boolean}){
 if(!manager.workspace||manager.workspace.layout==='single')return null;
 return <button className="gs-return-single" disabled={locked}
   title={locked?'请先结束编辑或绘制':'保留当前图面，其他图面可从图面布局重新打开'}
   onClick={()=>manager.layout('single')}>返回单图</button>;
}
export function LayoutMenu({manager,locked}:{manager:PaneManager;locked:boolean}){
 const {workspace:ws,active,update,patch}=manager;
 return <><style>{gridCss}</style><ReturnToSingle manager={manager} locked={locked}/><WorkbenchMenu label="图面布局">
   {Object.entries(layouts).map(([key,label])=><button key={key} disabled={locked} aria-pressed={(ws?.layout||'single')===key} onClick={()=>manager.layout(key as MapWorkspace['layout'])}>{label}</button>)}
   {ws&&active&&<>
    <label>视图联动<select aria-label="视图联动" value={ws.link} onChange={e=>update(v=>{
      const link=e.target.value as MapWorkspace['link'];
      return link==='none'?{...v,link}:moveCamera({...v,link},active.id,active.view,true);
    })}>{Object.entries(links).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
    {ws.panes.slice(0,counts[ws.layout]).map(p=><label key={p.id}><input type="checkbox" checked={p.linked} onChange={()=>update(v=>({...v,panes:v.panes.map(q=>q.id===p.id?{...q,linked:!q.linked}:q)}))}/>{p.name} 参与联动</label>)}
    <button onClick={()=>patch(p=>({...p,fit_mode:'auto'}))}>恢复自动定位</button>
    <button onClick={()=>update(v=>({...v,split:[.5,.5],panes:v.panes.map(p=>({...p,fit_mode:'auto'}))}))}>全部定位并均分</button>
    <button onClick={()=>{const name=window.prompt('图面名称',active.name)?.trim();if(name)patch(p=>({...p,name:name.slice(0,200)}));}}>重命名图面</button>
    <button disabled={locked||ws.panes.length===1} onClick={()=>{
      if(!window.confirm('删除当前图面配置？工程图层会保留。'))return;
      update(v=>{const panes=v.panes.filter(p=>p.id!==active.id);
        return {...v,panes,active_pane_id:panes[0].id,layout:panes.length===3?'main':panes.length===2?'columns':'single'};});
    }}>删除当前图面</button>
   </>}
 </WorkbenchMenu></>;
}
type Props=MapPaneProps&{manager:PaneManager;globe:boolean;activate:(id:string)=>void;locked:boolean;focusIds?:string[]};
function Frame({base,pane,expanded,maximize}:{base:Props;pane:MapFrame;expanded:boolean;maximize:()=>void}){
 const {manager:m,project,contents}=base,active=m.active?.id===pane.id;
 const node=useRef<HTMLDivElement>(null),[scale,setScale]=useState<HTMLSpanElement|null>(null);
 const [size,setSize]=useState([0,0]),interacted=useRef(false),latest=useRef({base,pane});
 latest.current={base,pane};
 const exporter=useRef<Parameters<NonNullable<MapPaneProps['onRegisterExport']>>[0]>(null);
 useEffect(()=>{if(active)base.onRegisterExport?.(exporter.current);},[active,pane.view.mode]);
 useEffect(()=>{
   let previous:number[]|null=null,frame=0;
   let anchor:{zoom:number;size:number[];last:number}|null=null;
   const observer=new ResizeObserver(([entry])=>{
     const {width,height}=entry.contentRect;
     if(!width||!height)return;
     cancelAnimationFrame(frame);
     frame=requestAnimationFrame(()=>{
       const {pane:p,base:b}=latest.current;
       const next=[Math.round(width),Math.round(height)];
       if(previous&&!(b.manager.active?.id===p.id&&b.mapLink?.canvas?.following())&&p.fit_mode==='manual'&&(b.manager.workspace?.link==='none'||!p.linked)){
         if(!anchor||Math.abs(p.view.zoom-anchor.last)>.001)anchor={zoom:p.view.zoom,size:previous,last:p.view.zoom};
         const zoom=resizeZoom(anchor.zoom,anchor.size,next);
         anchor.last=zoom;
         if(Math.abs(zoom-p.view.zoom)>.001)b.manager.camera(p.id,{zoom},false);
       }else anchor=null;
       previous=next;setSize(next);
     });
   });
   observer.observe(node.current!);return()=>{observer.disconnect();cancelAnimationFrame(frame);};
 },[]);
 const layers=visibleLayers(project,pane);
 const view=!base.globe&&pane.view.mode==='3d'?{...pane.view,mode:'2d' as const}:pane.view;
 const local={...contents};
 for(const {layer_id:id} of pane.layers)if(contents[id])local[id]=paneContent(project,pane.id,id,contents[id]);
 const ids=active&&pane.fit_mode==='manual'?base.focusIds:null;
 const bounds=ids||pane.fit_mode==='auto'?extentOf(layers,local,ids):null;
 let fit=active?base.fit:null;
 if(bounds&&size[0]){
   fit='fit-'+[...bounds,...size,view.crs,view.mode].join('/');
   local[fit]={kind:'vector',descriptor:{bbox:bounds}};
 }
 function interact(){interacted.current=true;if(!active&&!base.locked)base.activate(pane.id);}
 return <section className="gs-frame" data-active={active} onPointerDownCapture={()=>{if(!active&&!base.locked)base.activate(pane.id);}}>
   <header onDoubleClick={e=>{if(m.workspace?.layout!=='single'&&!(e.target as HTMLElement).closest('button'))maximize();}}><button aria-pressed={active} onClick={()=>{if(!base.locked)base.activate(pane.id);}}>{pane.name}</button>
    <small>{view.mode.toUpperCase()} · <CrsName code={view.mode==='3d'?'EPSG:4326':view.crs}/></small>
    <span className="gs-map-scale" ref={setScale}/>
    {active&&<ReturnToSingle manager={m} locked={base.locked}/>}
    {m.workspace?.layout!=='single'&&<button disabled={base.locked} title={expanded?'恢复布局':'临时最大化图面'} onClick={maximize}>{expanded?'还原':'⛶'}</button>}
   </header>
   <div ref={node} className="gs-frame-body" onPointerDownCapture={interact} onWheelCapture={interact} onKeyDownCapture={interact}>
   <MapPane {...base} mapLink={active?base.mapLink:null} project={{...project,layers,view}} controlled contents={local} fit={fit} scaleTarget={scale}
     onRegisterExport={fn=>{exporter.current=fn;if(active)base.onRegisterExport?.(fn);}}
     onCoordinates={active?base.onCoordinates:undefined} onRasterLegend={active?base.onRasterLegend:undefined}
     onIdentify={active?base.onIdentify:()=>{}} onSelectFeatures={active?base.onSelectFeatures:undefined}
     onMapContext={active?base.onMapContext:undefined} selection={active?base.selection:[]} selectionFit={active?base.selectionFit:undefined}
     featureEdit={active&&base.featureEdit} onGeometryEdit={active?base.onGeometryEdit:undefined}
     onDrawPoint={active?base.onDrawPoint:undefined} draft={active?base.draft:null}
     onView={(center,zoom,camera)=>{
       const manual=interacted.current;interacted.current=false;
       if(!manual&&pane.fit_mode==='manual'&&!ids)return;
       if(!manual&&Math.abs(view.zoom-zoom)<1e-5&&center.every((v,i)=>Math.abs(v-view.center[i])<1e-6))return;
       m.camera(pane.id,{center,zoom,...camera},manual);
     }}/>
   </div>
 </section>;
}
export function MapGrid(props:Props){
 const loadPreview=React.useMemo(()=>previewPool((url:string,signal:AbortSignal)=>api('GET',url,undefined,signal)),[props.project.id]);
 const {manager:m}=props,ws=m.workspace!;
 const [max,setMax]=useState(''),root=useRef<HTMLDivElement>(null);
 const [width,setWidth]=useState(1000);
 useEffect(()=>{const obs=new ResizeObserver(([e])=>setWidth(e.contentRect.width));obs.observe(root.current!);return()=>obs.disconnect();},[]);
 useEffect(()=>setMax(''),[ws.layout,props.project.id]);
 const panes=ws.panes.slice(0,counts[ws.layout]);
 const compact=width<600||(width<860&&panes.length>2);
 const shown=compact||max?panes.filter(p=>p.id===ws.active_pane_id):panes;
 const cols=shown.length>1&&ws.layout!=='rows',rows=shown.length>2||shown.length===2&&ws.layout==='rows';
 const [x,y]=ws.split;
 const split=(v:number)=>'minmax(0,'+v+'fr) minmax(0,'+(1-v)+'fr)';
 function drag(e:React.PointerEvent,axis:number){
   if(!e.currentTarget.hasPointerCapture(e.pointerId))return;
   const r=root.current!.getBoundingClientRect();
   const value=Math.max(.15,Math.min(.85,axis?(e.clientY-r.top)/r.height:(e.clientX-r.left)/r.width));
   m.update(v=>({...v,split:axis?[v.split[0],value]:[value,v.split[1]]}));
 }
 return <div className="gs-grid-wrap" ref={root}>
   {compact&&panes.length>1&&<nav>{panes.map(p=><button disabled={props.locked} key={p.id} aria-pressed={p.id===ws.active_pane_id} onClick={()=>props.activate(p.id)}>{p.name}</button>)}</nav>}
   <div className="gs-frames" data-count={shown.length} style={{gridTemplateColumns:cols?split(x):'1fr',gridTemplateRows:rows?split(y):'1fr'}}>
    {shown.map(p=><Frame key={p.id} base={{...props,loadPreview}} pane={p} expanded={!!max} maximize={()=>{if(!props.locked){props.activate(p.id);setMax(max?'':p.id);}}}/>)}
    {[cols,rows].map((show,i)=>show&&<div key={i} role="separator" aria-label={i?'调整图面高度':'调整图面宽度'} className={'gs-split gs-split-'+i}
       style={i?{top:y*100+'%',left:shown.length===3?x*100+'%':0}:{left:x*100+'%'}}
       onPointerDown={e=>e.currentTarget.setPointerCapture(e.pointerId)} onPointerMove={e=>drag(e,i)}/>)}
   </div>
 </div>;
}
