import React,{useState,useRef,useEffect} from 'react';
import {api,type Project} from './api.ts';
import {terrainLayers} from './globeTerrain.mjs';

type Area=[number,number,number,number];
type Scenario={id:string;version:string;low:string;high:string;area:Area;seed:string};
const full:Area=[0,0,1,1];
const ha=(n:number)=>(n/10000).toLocaleString('zh-CN',{maximumFractionDigits:3});
export function AgentTerrain({project,contents}:{project:Project;contents:Record<string,any>}){
 const layers:Project['layers']=terrainLayers(project.layers,contents);
 const initial=layers.length===1?layers[0]:undefined;
 const key='geospace:flood:'+project.id;
 const [saved,save]=useState<Scenario[]>(()=>{try{const items=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(items)?items:[]}catch{return []}});
 const [form,set]=useState<Scenario>({id:initial?.id||'',version:initial?.resource.version||'',low:'1300',high:'1320',area:full,seed:''});
 const [data,result]=useState<any>();
 const [error,fail]=useState('');
 const [busy,wait]=useState(false);
 const origin=useRef<number[]>();
 const [drag,draw]=useState<Area>();
 const job=useRef<AbortController>();
 const layer=layers.find(l=>l.id===form.id&&l.resource.version===form.version);
 useEffect(()=>()=>job.current?.abort(),[]);
 function change(p:Partial<Scenario>){job.current?.abort();wait(false);set({...form,...p});result(undefined);fail('')}
 async function run(f:Scenario){
   const target=layers.find(l=>l.id===f.id&&l.resource.version===f.version);
   if(!target){fail('图层不可用或版本已变化，请重新选择。');return}
   const start=f.seed.trim()?f.seed.trim().split(/[,，\s]+/).map(Number):undefined;
   if(start&&(start.length!==2||!start.every(Number.isFinite))){fail('请输入种子点经度、纬度');return}
   if(!f.low||!f.high||+f.high<+f.low){fail('请输入水位，目标需大于或等于基线。');return}
   job.current?.abort();const ctrl=new AbortController();job.current=ctrl;
   set(f);fail('');wait(true);result(undefined);
   try{
    const r=await api('POST','/v1/projects/'+project.id+'/layers/'+f.id+'/scene-analysis',
      {mode:'flood',level:+f.high,baseline:+f.low,start,region:f.area,resource_version:f.version},ctrl.signal);
    if(r.grid_crs!=='EPSG:6933')throw Error('后端未提供可比较的等面积网格。');
    if(!ctrl.signal.aborted)result(r);
   }catch(e:any){if(!ctrl.signal.aborted)fail(e.message)}finally{if(!ctrl.signal.aborted)wait(false)}
 }
 function persist(){
  const list=[form,...saved].slice(0,20);
  try{localStorage.setItem(key,JSON.stringify(list));save(list)}catch{fail('浏览器本地空间不足，请导出记录')}
 }
 const [x,y,r,b]=drag||form.area;
 const point=(e:React.PointerEvent)=>{const box=e.currentTarget.getBoundingClientRect();return [(e.clientX-box.left)/box.width,(e.clientY-box.top)/box.height].map(v=>Math.min(1,Math.max(0,v)))};
 return <><h2>水位方案对比</h2>
 <p>基于单波段 DEM 试算静态淹没。请确认高程基准一致。未填种子点时，所有低于水位的有效像元都计入。</p>
 <div className="ga-fields">
 <label>高程图层<select aria-label="高程图层" value={layer?.id||''} onChange={e=>{const l=layers.find(l=>l.id===e.target.value);if(l)change({id:l.id,version:l.resource.version,area:full})}}><option disabled value="">请选择单波段 DEM</option>{layers.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</select></label>
 <label>基线 (m)<input type="number" value={form.low} onChange={e=>change({low:e.target.value})}/></label>
 <label>目标 (m)<input type="number" value={form.high} onChange={e=>change({high:e.target.value})}/></label>
 <label>种子点 · 可选<input placeholder="WGS84 经度，纬度" value={form.seed} onChange={e=>change({seed:e.target.value})}/></label>
 </div>
 <button className="ga-primary" disabled={!layer||busy} onClick={()=>run(form)}>{busy?'计算中…':'计算差异'}</button>
 {(x!==0||y!==0||r!==1||b!==1)&&<button onClick={()=>run({...form,area:full})}>恢复全区</button>}
 {!layers.length&&<p>请先导入单波段 DEM。</p>}
 {error&&<p role="alert">{error}</p>}
 {data&&layer&&<>
 <div className="ga-grid" style={{aspectRatio:data.width+'/'+data.height}} onPointerDown={e=>{origin.current=point(e);e.currentTarget.setPointerCapture(e.pointerId)}}
 onPointerMove={e=>{
   if(!origin.current)return;
   const [u,v]=origin.current,[i,j]=point(e);
   draw([Math.min(i,u),Math.min(j,v),Math.max(i,u),Math.max(j,v)])
 }} onPointerCancel={()=>{origin.current=undefined;draw(undefined)}} onPointerUp={e=>{
   draw(undefined);
   if(!origin.current)return;
   const [u,v]=origin.current,[i,j]=point(e);origin.current=undefined;
   if(Math.abs(u-i)>.01&&Math.abs(v-j)>.01)void run({...form,area:[Math.min(u,i),Math.min(v,j),Math.max(u,i),Math.max(v,j)]})
 }}>
 <img draggable={false} alt="淹没差异等面积网格" src={'data:image/png;base64,'+data.png}/>
 <span style={{left:x*100+'%',top:y*100+'%',width:(r-x)*100+'%',height:(b-y)*100+'%'}}/></div>
 <p><i style={{background:"#1f5da8"}}/> 基线　<i style={{background:"#0ecec8"}}/> 新增淹没　·　拖动框选统计范围</p>
 <h3 role="status">{ha(data.baseline_m2)} → {ha(data.flooded_m2)} ha　新增 {ha(data.added_m2)} ha</h3>
 <p>EPSG:6933 · {data.width} × {data.height} 采样网格 · {data.valid_cells} 个有效统计像元。先计算全图{form.seed?'四邻域连通性':'水位掩膜'}再统计选区，结果仅供初筛。</p>
 <button onClick={persist}>保存方案到本机</button>
 <a download="flood-comparison.csv" href={'data:text/csv;charset=utf-8,'+encodeURIComponent('baseline_m,level_m,baseline_m2,total_m2,added_m2,valid_cells,cell_m2,left,top,right,bottom\n'+[+form.low,+form.high,data.baseline_m2,data.flooded_m2,data.added_m2,data.valid_cells,data.cell_m2,...form.area].map(Number).join(',')+'\n')}>导出 CSV</a>　
 <a download="flood-comparison.json"  href={'data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify({project:project.id,layer:layer.name,parameters:form,region_units:'normalized grid left top right bottom',...data,png:undefined},null,2))}>导出计算记录</a>
 </>}
 {saved.length>0&&<><h3>本机方案 · 最近 20 项</h3>{saved.map((f,i)=><button key={i} onClick={()=>run(f)}>复算 {f.low} → {f.high} m · {layers.find(l=>l.id===f.id)?.name||'图层失效'}</button>)}</>}
 </>
}
