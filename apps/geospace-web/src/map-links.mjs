// Each controller owns one visible active pane and, when explicitly driving,
// one fresh publisher UUID. Discovery and following never create a publisher.
const SID=/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/i;
const HOSTS=['qgis','arcgis-pro','geospace-web'];
function validBbox(v) {
  return Array.isArray(v)&&v.length===4&&v.every(Number.isFinite)&&v[0]>=-180&&v[2]<=180&&v[1]>=-90&&v[3]<=90&&v[0]<v[2]&&v[1]<v[3]&&v[2]-v[0]<180;
}
function validRow(row) {
  return row && SID.test(row.session_id) && HOSTS.includes(row.host) &&
    Number.isSafeInteger(row.sequence)&&row.sequence>0&&validBbox(row.wgs84_extent)&&
    (row.kind==='viewport'||row.kind==='selection'&&Number.isSafeInteger(row.selection_count)&&row.selection_count>0);
}
const tip = '默认关闭。来源和跟随端不会双向回写。';
export function createMapLinkController({projectId,port,alive,notify,call,uuid=()=>crypto.randomUUID(),
  later=setTimeout,clear=clearTimeout,now=Date.now,pollMs=1500,heartbeatMs=15000,debounceMs=200}) {
  if(!/^[a-z\d-]{1,128}$/i.test(projectId))throw new Error('无效的工程标识');
  const path='/v1/projects/'+projectId+'/map-links';
  let state={role:'off',ready:!!port.canvas,sources:[],sourceId:'',note:tip,error:'',busy:false,last:null};
  let job=null,generation=0,timer=null,read=null,watch=null,disposed=false;
  const owned=new Set();
  function patch(p){if(!disposed){state={...state,...p};notify(state);}}
  function clearNext(){if(timer!==null)clear(timer);timer=null;}
  function eligible(j){return !disposed&&job===j&&alive()&&port.canvas===j.canvas;}
  function release(note=tip,error=''){
    const previous=job;
    job=null;++generation;clearNext();
    if(read){read.abort();read=null;}
    watch?.();watch=null;
    if(previous){
      previous.write?.abort();
      if(previous.role==='follow')previous.canvas.restore();
      if(previous.role==='drive'){
        // The service keeps closed UUIDs tombstoned, including close-before-first-upsert.
        try { Promise.resolve(call('POST',path+'/'+previous.id+'/close',{})).catch(()=>{}); }catch{}
      }
    }
    patch({role:'off',sourceId:'',last:null,note,error,busy:false});
  }
  function available(){return !disposed&&!!port.canvas&&alive();}
  async function refresh(){
    if(disposed||read||!alive())return;
    const token=generation,owner=job,abort=new AbortController();read=abort;
    patch({busy:true});
    try{
      const response=await call('GET',path,undefined,abort.signal);
      if(disposed||token!==generation||abort.signal.aborted||!alive())return;
      if(!Array.isArray(response?.links)||!response.links.every(validRow))throw new Error('GIS 服务返回了无法使用的联动来源列表。');
      const sources=response.links.filter(s=>!owned.has(s.session_id));
      patch({sources,error:''});
      if(owner?.role==='follow'&&eligible(owner)){
        const row=sources.find(r=>r.session_id===owner.id);
        if(!row){release('来源已离开或过期。已恢复本机视图，请重新选择来源。');return;}
        if(owner.sequence<row.sequence){
          // Heartbeats with unchanged geometry must not refit an interactive map.
          const key=JSON.stringify([row.kind,row.wgs84_extent,row.selection_count]);
          if(owner.key!==key){owner.canvas.follow(row.wgs84_extent);owner.key=key;}
          owner.sequence=row.sequence;
          patch({last:row,note:row.kind==='selection'?'正在跟随所选要素的范围；本机选择集不变。':'正在跟随来源的二维视域；不会保存为工程视图。'});
        }
      }
    }catch(e){
      if(disposed||token!==generation||abort.signal.aborted)return;
      const reason=e?.message||'无法读取联动来源。';
      if(owner?.role==='follow'){release('已停止跟随并恢复本机视图。',reason);patch({sources:[]});}
      else patch({sources:[],error:reason});
    }finally{
      if(read===abort)read=null;
      if(!disposed&&token===generation){patch({busy:false});if(owner?.role==='follow'&&eligible(owner)){clearNext();timer=later(refresh,pollMs);}}
    }
  }
  function scheduleSend(j,wait){
    if(!eligible(j))return;
    // First event wins the deadline: a continuous stream of render/selection
    // updates may coalesce, but can never postpone a heartbeat indefinitely.
    const due=now()+wait;
    if(timer!==null&&j.due<=due)return;
    clearNext();j.due=due;
    timer=later(()=>{timer=null;void send(j);},wait);
  }
  async function send(j){
    if(!eligible(j))return;
    if(j.write){j.queued=true;return;}
    try{
      const sample=j.canvas.sample(j.kind),key=JSON.stringify(sample);
      if(key===j.key&&now()-j.sent<heartbeatMs){
        scheduleSend(j,Math.max(1,heartbeatMs-(now()-j.sent)));return;
      }
      const abort=new AbortController();j.write=abort;
      const receipt=await call('POST',path+'/'+j.id,{host:'geospace-web',sequence:++j.sequence,...sample},abort.signal);
      if(!eligible(j))return;
      if(!validRow(receipt)||receipt.session_id!==j.id||receipt.host!=='geospace-web'||receipt.sequence!==j.sequence||receipt.kind!==sample.kind)
        throw new Error('服务未确认本次广播的范围。');
      j.key=key;j.sent=now();
      patch({last:receipt,error:'',note:sample.kind==='selection'?'正在广播所选范围与数量，不发送要素本身。':'正在广播此图面的二维视域。'});
    }catch(e){
      if(eligible(j))release('已停止广播；其他客户端不再收到此来源。',e?.message||'发送地图范围失败。');
    }finally{
      if(j.write){j.write=null;if(eligible(j)){const queued=j.queued;j.queued=false;scheduleSend(j,queued?debounceMs:heartbeatMs);}}
    }
  }
  function drive(){
    if(!available())return;
    release();let id;
    try{id=uuid();if(!SID.test(id))throw new Error();}catch{patch({error:'此浏览器无法创建安全会话标识。请使用本机地址或 HTTPS。'});return;}
    owned.add(id);
    const j=job={role:'drive',canvas:port.canvas,id,kind:'viewport',sequence:0,key:null,sent:0,write:null,queued:false};
    watch=j.canvas.watch(()=>{if(eligible(j)&&!j.canvas.following())scheduleSend(j,debounceMs);});
    patch({role:j.role,sources:[],note:'正在发送当前图面的实际范围…'});
    void send(j);
  }
  function setKind(kind){
    if(job?.role!=='drive'||!['viewport','selection'].includes(kind))return;
    try{job.canvas.sample(kind);}catch(e){patch({error:e.message});return;}
    job.kind=kind;job.key=null;void send(job);
  }
  function follow(id){
    if(!available()||!state.sources.some(r=>r.session_id===id)||id===job?.id)return;
    release(); const j=job={role:'follow',canvas:port.canvas,id,sequence:-1,key:null};
    patch({role:j.role,sourceId:id,note:'正在核实来源并定位当前图面…'});
    void refresh();
  }
  function visibility(){if(!alive()){release('页面已离开；返回后需重新启用联动。');patch({sources:[]});}}
  const unsubscribe=port.subscribe(()=>{
    if(job&&job.canvas!==port.canvas)release('活动图面已切换；如需联动，请重新选择。');
    patch({ready:!!port.canvas});
  });
  patch({});
  return {drive,follow,refresh,setKind,visibility,
    stop:()=>release('联动已关闭，当前图面由本机控制。'),
    dispose(){disposed=true;release();unsubscribe();}};
}
