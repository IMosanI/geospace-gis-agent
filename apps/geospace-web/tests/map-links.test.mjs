import test from 'node:test';
import assert from 'node:assert/strict';
import {createMapLinkController} from '../src/map-links.mjs';

const SID='1a4d7e16-98d5-4ca8-bfb0-11595c50b136',REMOTE='0b31767c-457b-4aa3-915c-afc414b1de3e';
const sample={kind:'viewport',view:{crs:'OGC:CRS84',extent:[114,28,116,30]}};
const row={session_id:REMOTE,host:'qgis',sequence:1,kind:'selection',selection_count:2,wgs84_extent:[115,29,115.5,29.3]};
const turn=()=>new Promise(resolve=>setImmediate(resolve));
function setup(custom={}){
 let state=null,time=100,visible=true,moved,bind;
 const comm=[],fits=[],timers=new Map();let seq=0,restores=0;
 const canvas={sample:k=>k==='selection'?{...sample,kind:k,selection_count:2}:sample,
   follow:b=>fits.push(b),restore:()=>restores++,following:()=>false,
   watch:fn=>{moved=fn;return()=>{moved=undefined;};}};
 const port={canvas,subscribe:fn=>{bind=fn;return()=>{};}};
 const c=createMapLinkController({projectId:'project-a',port,alive:()=>visible,notify:s=>state=s,uuid:()=>SID,
   later:(fn,n)=>{timers.set(++seq,{fn,n});return seq;},clear:t=>timers.delete(t),now:()=>time,
   call:async(method,path,body,signal)=>{comm.push({method,path,body,signal});return custom.call?custom.call(method,path,body,signal):method==='POST'&&body?.host?
    {...body,session_id:SID,wgs84_extent:body.view.extent}: {links:[row]};}});
 return {c,port,comm,fits,restore:()=>restores,state:()=>state,moved:()=>moved?.(),
   time:t=>{time=t;},tick:()=>{const e=[...timers.entries()][0];if(e){timers.delete(e[0]);e[1].fn();}},hide:()=>{visible=false;c.visibility();},swap:()=>{port.canvas=null;bind();}};
}
test('off does not contact service; browsing sources only GETs, explicit drive sends actual bbox and heartbeats',async()=>{
 const h=setup();assert.deepEqual(h.comm,[]);await h.c.refresh();assert.equal(h.comm[0].method,'GET');
 h.c.drive();await turn();assert.deepEqual(h.comm[1].body,{host:'geospace-web',sequence:1,...sample});
 h.moved();h.tick();await turn();assert.equal(h.comm.length,2);
 h.time(15101);h.tick();await turn();assert.equal(h.comm[2].body.sequence,2);
 h.c.setKind('selection');await turn();assert.equal(h.comm[3].body.selection_count,2);
 assert.deepEqual(Object.keys(h.comm[3].body).sort(),['host','kind','selection_count','sequence','view']);
 h.swap();assert.equal(h.state().role,'off');assert.match(h.comm.at(-1).path,/\/close$/);h.moved();h.tick();assert.equal(h.comm.length,5);
});
test('follow applies only fresh enclosures and never publishes; disappearance restores and requires reselection',async()=>{
 let links=[row];const h=setup({call:async()=>({links})});
 await h.c.refresh();h.c.follow(REMOTE);await turn();assert.equal(h.state().role,'follow');
 assert.deepEqual(h.fits,[row.wgs84_extent]);assert.equal(h.state().last.selection_count,2);
 links=[{...row,sequence:2}];h.tick();await turn();assert.equal(h.fits.length,1);
 links=[{...row,wgs84_extent:[-4,40,-3,41],sequence:3}];h.tick();await turn();assert.equal(h.fits.length,2);
 links=[{...row,sequence:2}];h.tick();await turn();assert.equal(h.fits.length,2);
 links=[];h.tick();await turn();assert.equal(h.state().role,'off');assert.equal(h.restore(),1);
 links=[row];await h.c.refresh();assert.equal(h.state().role,'off');assert.ok(h.comm.every(c=>c.method==='GET'));h.c.dispose();
});
test('late response after pane removes canvas / hidden tab / unmount is never applied; switching sources ignores prior reads',async()=>{
 for(const release of [h=>h.swap(),h=>h.hide(),h=>h.c.dispose()]){
   let n=0,finish;const h=setup({call:()=>++n===1?{links:[row]}:new Promise(res=>{finish=res;})});
   await h.c.refresh();h.c.follow(REMOTE);release(h);finish({links:[row]});await turn();assert.equal(h.fits.length,0);
   assert.ok(h.comm.every(c=>c.method==='GET'));assert.equal(h.comm.at(-1).signal.aborted,true);
 }
});
test('self-source not listed and cannot be followed; update races do not republish after role switch',async()=>{
 let finish;const h=setup({call:(m,p)=>m==='POST'&&!p.endsWith('/close')?new Promise(res=>{finish=res;}):{links:[row,{...row,session_id:SID,host:'geospace-web'}]}});
 h.c.drive();await h.c.refresh();assert.deepEqual(h.state().sources.map(r=>r.session_id),[REMOTE]);h.c.follow(SID);assert.equal(h.state().role,'drive');
 h.c.follow(REMOTE);await turn();finish({});h.tick();await turn();assert.equal(h.state().role,'follow');
 assert.equal(h.comm.filter(c=>c.method==='POST'&&!c.path.endsWith('/close')).length,1);
});
test('malformed or unavailable source fails closed and restores temporary view',async()=>{
 let links=[row];const h=setup({call:async()=>({links})});await h.c.refresh();h.c.follow(REMOTE);await turn();
 links=[{...row,wgs84_extent:[179,20,-179,30],sequence:2}];h.tick();await turn();assert.equal(h.state().role,'off');assert.equal(h.restore(),1);assert.equal(h.fits.length,1);
});
