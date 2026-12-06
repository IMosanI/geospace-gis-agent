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
  const [compPreset,setCompPreset]=useState<'all_6band'|'water_4band'|'rgb_nir'>('all_6band');
  const [compScale,setCompScale]=useState('200');
  const [compCrs,setCompCrs]=useState('EPSG:32650');
  const [compCloud,setCompCloud]=useState('40');
  const [compReducer,setCompReducer]=useState<'median'|'mean'|'p25'>('median');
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
  const compositeReady=Boolean(ready&&dataset&&start.trim()&&end.trim()&&extent.every(v=>String(v).trim()!==''));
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
  function compose(event:React.FormEvent){
    event.preventDefault();
    if(!ready||!dataset)return;
    if(!start||!end||extent.some(v=>String(v).trim()==='')){
      setError('请先在上方填写完整的 WGS84 范围与起止日期。');
      return;
    }
    void perform(async signal=>{
      const compId=`comp:${start}:${end}:${extent.join(',')}:${compPreset}:${compScale}:${compCrs}:${compCloud}:${compReducer}`;
      const key=attempts.current.get(compId)||crypto.randomUUID();
      attempts.current.set(compId,key);
      await api('POST',`/v1/projects/${projectId}/tasks`,{
        request_key:key,
        tool_id:'earthengine.s2_composite',
        implementation_id:'earthengine',
        input:{
          collection_id:dataset.id,
          bbox:extent.map(Number),
          start,
          end,
          band_preset:compPreset,
          target_crs:compCrs.trim()||'EPSG:32650',
          scale_m:Number(compScale),
          max_cloud_percent:Number(compCloud),
          reducer:compReducer,
        },
        output_name:`S2合成 ${start}~${end} (${compScale}m)`,
      },signal);
      if(signal.aborted)return;
      attempts.current.delete(compId);
      setNotice('Sentinel-2 区域无云合成任务已提交。成功后，多波段 GeoTIFF 会加入当前工程。');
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
    <form onSubmit={compose}>
      <fieldset className="gs-gee-grid" disabled={busy||!ready}>
        <legend>区域无云合成（Sentinel-2）</legend>
        <label>波段方案<select aria-label="波段方案" value={compPreset} onChange={e=>setCompPreset(e.target.value as any)}><option value="all_6band">全6波段 (B2–B12)</option><option value="water_4band">水体4波段 (B3/4/8/11)</option><option value="rgb_nir">基础4波段 (B2/3/4/8)</option></select></label>
        <label>合成方法<select aria-label="合成方法" value={compReducer} onChange={e=>setCompReducer(e.target.value as any)}><option value="median">中值 (Median)</option><option value="mean">均值 (Mean)</option><option value="p25">25%分位 (P25)</option></select></label>
        <label>投影坐标系<input aria-label="投影坐标系" type="text" required value={compCrs} onChange={e=>setCompCrs(e.target.value)}/></label>
        <label>分辨率（米）<input aria-label="分辨率（米）" type="number" required min={10} max={1000} step="any" value={compScale} onChange={e=>setCompScale(e.target.value)}/></label>
        <label>最大云量（%）<input aria-label="最大云量（%）" type="number" required min={0} max={100} step="any" value={compCloud} onChange={e=>setCompCloud(e.target.value)}/></label>
        <button type="submit" disabled={busy||!compositeReady} title={!compositeReady?'请先在上方填写完整的 WGS84 检索范围与起止日期':undefined}>合成多波段影像并加入地图</button>
      </fieldset>
      {ready&&!compositeReady&&<small className="gs-muted">提示：请先在上方填写完整的 WGS84 范围与起止日期后再提交区域合成。</small>}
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
