import test from 'node:test';
import assert from 'node:assert/strict';
import {initialWorkspace,arrange,extentOf,moveCamera,visibleLayers,resizeZoom} from '../src/workbench/mapWorkspace.mjs';
import {rasterDisplayDefaults} from '../src/workbench/rasterStyle.mjs';
import {validateCall} from '../src/gateway.mjs';

const project={view:{mode:'2d',zoom:10,center:[114,25],pitch:0,bearing:0},layers:[
 {id:'roads',visible:true,resource:{kind:'dataset'},style:{color:'blue'}},
 {id:'image',visible:true,resource:{kind:'raster'},style:{}},
 {id:'hidden',visible:false}
]};
test('all five layouts restore the active and hidden frames without losing camera or style',()=>{
 let ws=arrange(initialWorkspace(project),'grid');
 assert.equal(ws.panes.length,4);
 ws=moveCamera(ws,'p4',{...project.view,zoom:15},true);
 ws.active_pane_id='p4';
 for(const key of ['single','columns','rows','main','grid'])ws=arrange(ws,key);
 assert.equal(ws.panes.find(p=>p.id==='p4').view.zoom,15);
 assert.equal(ws.panes.find(p=>p.id==='p1').view.zoom,10);
 assert.equal(new Set(ws.panes.map(p=>p.id)).size,4);
});
test('layer references share resources but local visibility and styling remain independent',()=>{
 const p=initialWorkspace(project).panes[0];
 const a=visibleLayers(project,{...p,layers:[{layer_id:'roads',visible:false,style_override:{color:'red'}}]});
 assert.equal(a[0].resource,project.layers[0].resource);
 assert.equal(a[0].style.color,'red');
 assert.equal(visibleLayers(project,p)[0].style.color,'blue');
 assert.equal(visibleLayers(project,p)[0].visible,true);
});
test('fit covers visible vector and raster extents, accepts selection, and preserves focus during resize',()=>{
 const contents={roads:{descriptor:{bbox:[114,25,115,26]}},image:{bounds:[113,25,114,27]},hidden:{bounds:[0,0,1,1]}};
 assert.deepEqual(extentOf(project.layers,contents),[113,25,115,27]);
 assert.deepEqual(extentOf(project.layers,contents,['roads']),[114,25,115,26]);
 assert.equal(extentOf([],contents),null);
 assert.equal(resizeZoom(15,[800,600],[400,400]),14);
 const first=arrange(initialWorkspace(project,{...project.view,zoom:15}),'columns');
 assert.deepEqual(first.panes.map(p=>p.fit_mode),['manual','auto']);
 const reduced=arrange({...first,link:'camera'},'single');
 assert.equal(moveCamera(reduced,'p1',project.view,true).panes[1].view.zoom,15);
});
test('camera links synchronize only opted-in frames and keep pitch out of planar views',()=>{
 const ws=arrange(initialWorkspace(project),'grid');
 ws.panes[2]={...ws.panes[2],linked:false};
 ws.panes[3]={...ws.panes[3],view:{...project.view,mode:'3d'}};
 const v={mode:'3d',center:[116,29],zoom:12,bearing:35,pitch:45};
 for(const link of ['none','center','scale','camera']){
  const p=moveCamera({...ws,link},'p1',v,true).panes;
  assert.deepEqual(p[1].view.center,link==='none'?project.view.center:v.center);
  assert.equal(p[1].view.zoom,['scale','camera'].includes(link)?12:10);
  assert.equal(p[1].view.pitch,0);
  assert.equal(p[3].view.pitch,link==='camera'?45:0);
  assert.deepEqual(p[2].view,project.view);
  assert.deepEqual(moveCamera({...ws,link},'p1',v,false).panes[1].view,project.view);
 }
});
test('RGB defaults use actual file positions and preview proxy restricts pane identifiers',()=>{
 const d=rasterDisplayDefaults({count:4,provenance:{spectral:{rgb:[3,4,2]}}},'rgb');
 assert.deepEqual([d.red,d.green,d.blue],[3,4,2]);
 const path='/v1/projects/abc/layers/l1/preview.png?pane=';
 assert.doesNotThrow(()=>validateCall({path:path+'p3'}));
 for(const key of ['p5','p0','p1&pane=p2'])assert.throws(()=>validateCall({path:path+key}));
});

import {previewPool} from '../src/workbench/mapWorkspace.mjs';
test('identical previews share one request and cancelling a frame does not abort another',async()=>{
 let hits=0;
 const preview=previewPool(async(url,signal)=>{hits++;await Promise.resolve();signal.throwIfAborted();return url;});
 const content={descriptor:{id:'a',version:'1'},preview_url:'one',preview_raster_style:{band:1}};
 const a=new AbortController(),b=new AbortController();
 const first=preview(content,a.signal),second=preview({...content,preview_url:'two'},b.signal);
 a.abort();
 assert.deepEqual(await Promise.all([first,second]),['one','one']);
 assert.equal(hits,1);
 await preview({...content,preview_raster_style:{band:2}},b.signal);
 assert.equal(hits,2);
});
test('return to single shows the active frame and preserves other frame configurations',()=>{
 for(const layout of ['columns','rows','main','grid']){
   const ws=arrange(initialWorkspace(project),layout);
   const last=ws.panes.at(-1);
   const active={...last,view:{...last.view,mode:'3d',pitch:45},layers:last.layers.slice(1)};
   ws.panes[ws.panes.length-1]=active;
   const single=arrange({...ws,active_pane_id:active.id},'single');
   assert.equal(single.panes[0].id,single.active_pane_id);
   assert.deepEqual(single.panes[0],active);
   const reopened=arrange(single,layout);
   for(const pane of ws.panes)assert.deepEqual(reopened.panes.find(p=>p.id===pane.id),pane);
 }
});
