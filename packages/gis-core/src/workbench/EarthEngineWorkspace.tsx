import React,{useEffect,useRef,useState} from 'react';
import {api} from './api';

type Scene = {
  id:string; scene_id:string; acquired_at_ms:number; scene_cloud_percent:number;
  reference:{kind:'gee-scene';id:string;version:string};
};
type Catalog = {
  datasets:{id:string;name:string}[];
  status:{project_configured:boolean;sdk_available:boolean};
};

export function EarthEngineWorkspace({projectId,onAccepted}:{projectId:string;onAccepted:()=>void}) {
  const [catalog,setCatalog]=useState<Catalog>();
  const [scenes,setScenes]=useState<Scene[]>([]);
  const [extent,setExtent]=useState(['','','','']);
  const [start,setStart]=useState(''),[end,setEnd]=useState('');
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const lifetime=useRef<AbortController|null>(null);
  const attempts=useRef(new Map<string,string>());
  const path=`/v1/projects/${projectId}/gee`;
  useEffect(()=>{
    const controller=new AbortController();
    lifetime.current=controller;
    Promise.all([api('GET','/v1/earthengine/catalog',undefined,controller.signal),api('GET',`${path}/scenes`,undefined,controller.signal)])
      .then(([catalog,history])=>{if(!controller.signal.aborted){setCatalog(catalog);setScenes(history.scenes);}})
      .catch(reason=>{if(!controller.signal.aborted)setError(reason.message);});
    return ()=>controller.abort();
  },[path]);
  const dataset=catalog?.datasets[0];
  const ready=!!dataset&&catalog.status.project_configured&&catalog.status.sdk_available;
  async function perform(action:(signal:AbortSignal)=>Promise<void>){
    const signal=lifetime.current?.signal;
    if(!signal||signal.aborted||busy)return;
    setBusy(true);setError('');setNotice('');
    try{await action(signal);}
    catch(reason:any){if(!signal.aborted)setError(reason.message);}
    finally{if(!signal.aborted)setBusy(false);}
  }
  function search(event:React.FormEvent){
    event.preventDefault();
    if(!ready)return;
    void perform(async signal=>{
      const result=await api('POST',`${path}/search`,{collection_id:dataset.id,start,end,bbox:extent.map(Number)},signal);
      if(signal.aborted)return;
      setScenes(previous=>[...result.scenes,...previous].slice(0,100));
      setNotice(result.returned_count?`找到 ${result.returned_count} 个场景，已保存到工程。`:'这个范围和日期内没有场景。');
    });
  }
  function analyze(scene:Scene){
    if(!ready)return;
    void perform(async signal=>{
      const key=attempts.current.get(scene.id)||crypto.randomUUID();
      attempts.current.set(scene.id,key);
      await api('POST',`/v1/projects/${projectId}/tasks`,{request_key:key,tool_id:'earthengine.ndvi',
        implementation_id:'earthengine',input:{scene:scene.reference},output_name:`NDVI · ${scene.scene_id.split('/').at(-1)}`},signal);
      if(signal.aborted)return;
      attempts.current.delete(scene.id);
      setNotice('NDVI 任务已提交。成功后，GeoTIFF 会加入当前工程。');
      onAccepted();
    });
  }
  return <section className="gs-workspace-scroll gs-gee" aria-label="Earth Engine 遥感目录">
    <h2>{dataset?.name||'Earth Engine 遥感目录'}</h2>
    {catalog&&!ready&&<p className="gs-muted">需要在 GIS 服务中配置已授权的 Cloud 项目和 Earth Engine SDK。</p>}
    <form onSubmit={search}>
      <fieldset className="gs-gee-grid" disabled={busy||!ready}>
        <legend>检索范围（WGS84）</legend>
        {['西','南','东','北'].map((label,index)=><label key={label}>{label}<input type="number" required step="any"
          min={index%2===0?-180:-80} max={index%2===0?180:84} value={extent[index]}
          onChange={event=>setExtent(previous=>previous.map((value,i)=>i===index?event.target.value:value))}/></label>)}
        <label>开始日期<input type="date" required value={start} onChange={event=>setStart(event.target.value)}/></label>
        <label>结束日期（不含）<input type="date" required value={end} onChange={event=>setEnd(event.target.value)}/></label>
        <button className="gs-primary" type="submit">检索场景</button>
      </fieldset>
    </form>
    {notice&&<p role="status">{notice}</p>}
    {error&&<p role="alert" className="gs-error">{error}</p>}
    <h3>本工程场景</h3>
    {!scenes.length&&<p className="gs-muted">暂无已保存场景。</p>}
    {scenes.map(scene=><article className="gs-source-row" key={scene.id}>
      <strong>{scene.scene_id.split('/').at(-1)}</strong>
      <small>{new Date(scene.acquired_at_ms).toISOString().slice(0,10)} · 场景云量 {scene.scene_cloud_percent}%</small>
      <button disabled={!ready||busy} onClick={()=>analyze(scene)}>计算 NDVI 并加入地图</button>
    </article>)}
  </section>;
}
