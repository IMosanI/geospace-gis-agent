export const counts={single:1,columns:2,rows:2,main:3,grid:4};
/** @param {import('../contracts.generated.ts').MapView | null} [manualView] */
export function initialWorkspace(project,manualView=null){
 return {layout:'single',active_pane_id:'p1',link:'none',split:[.5,.5],groups:[],panes:[{
   id:'p1',name:'图面 1',view:manualView||project.view,linked:true,fit_mode:manualView?'manual':'auto',
   layers:project.layers.map(l=>({layer_id:l.id,visible:l.visible,style_override:null}))
 }]};
}
export function arrange(ws,layout){
 const n=counts[layout], panes=ws.panes.slice(),active=panes.find(p=>p.id===ws.active_pane_id);
 while(panes.length<n){
   const id=['p1','p2','p3','p4'].find(k=>!panes.some(p=>p.id===k));
   panes.push({...active,id,name:'图面 '+id.slice(1),fit_mode:'auto'});
 }
 if(!panes.slice(0,n).includes(active)){
   const i=panes.indexOf(active);
   [panes[0],panes[i]]=[active,panes[0]];
 }
 return {...ws,layout,panes};
}
export function extentOf(layers,contents,ids){
 const boxes=layers.filter(l=>ids?ids.includes(l.id):l.visible).map(l=>{
   const c=contents[l.id];
   return c?.bounds||c?.descriptor?.bbox||c?.descriptor?.bounds;
 }).filter(b=>b?.length===4&&b.every(Number.isFinite));
 if(!boxes.length)return null;
 return [0,1,2,3].map(k=>(k<2?Math.min:Math.max)(...boxes.map(b=>b[k])));
}
export function visibleLayers(project,pane){
 const layers=new Map(project.layers.map(l=>[l.id,l]));
 return pane.layers.flatMap(e=>{
   const l=layers.get(e.layer_id);
   return l?[{...l,visible:e.visible,style:e.style_override||l.style}]:[];
 });
}
export function moveCamera(ws,id,view,manual){
 const from=ws.panes.find(p=>p.id===id);
 return {...ws,panes:ws.panes.map((p,index)=>{
   if(p.id===id)return {...p,view,fit_mode:manual?'manual':p.fit_mode};
   if(index>=counts[ws.layout]||!manual||!from.linked||!p.linked||ws.link==='none')return p;
   const next={...p.view,center:view.center};
   if(ws.link!=='center')next.zoom=view.zoom;
   if(ws.link==='camera'){
     next.bearing=view.bearing;
     if(view.mode==='3d'&&p.view.mode==='3d')next.pitch=view.pitch;
   }
   return {...p,view:next,fit_mode:'manual'};
 })};
}
export function resizeZoom(zoom,oldSize,size){
 return Math.min(24,Math.max(0,zoom+Math.log2(Math.min(size[0]/oldSize[0],size[1]/oldSize[1]))));
}

// A grid owns the cache. Different views of the same source can share a sampled PNG.
export function previewPool(load){
 const pool=new Map();
 function preview(content,signal){
   const key=JSON.stringify([content.descriptor.id,content.descriptor.version,content.preview_raster_style]);
   let record=pool.get(key);
   if(!record){
     const abort=new AbortController();
     record={abort,readers:0,ready:false};
     record.value=load(content.preview_url,abort.signal).then(result=>{
       record.ready=true;
       for(const [id,entry] of pool)if(pool.size>16&&entry.ready)pool.delete(id);
       return result;
     },error=>{if(pool.get(key)===record)pool.delete(key);throw error;});
     pool.set(key,record);
   }
   record.readers++;
   const release=()=>{
     if(--record.readers===0&&!record.ready){
       pool.delete(key);record.abort.abort();
     }
   };
   signal.addEventListener('abort',release,{once:true});
   return record.value.finally(()=>{
     signal.removeEventListener('abort',release);
     if(!signal.aborted)release();
   });
 }
 return preview;
}

export function paneContent(project,paneId,id,content){
 const entry=project.workspace?.panes.find(p=>p.id===paneId)?.layers.find(row=>row.layer_id===id);
 if(!entry?.style_override||content?.kind!=='raster')return content;
 const raster=entry.style_override.raster;
 return {...content,preview_raster_style:raster,preview_url:raster?
   '/v1/projects/'+project.id+'/layers/'+id+'/preview.png?pane='+paneId:
   '/v1/rasters/'+content.descriptor.id+'/preview.png'};
}
