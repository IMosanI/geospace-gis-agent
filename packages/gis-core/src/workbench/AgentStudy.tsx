import {StudyFlow,rebind} from './StudyFlow.tsx';
import React,{useEffect,useRef,useState} from 'react';
import {api,type Project} from './api.ts';
import type {MapLinkPort} from './MapLinkPort.ts';

type Point=[number,number];
type Extent=[number,number,number,number];
type Props={project:Project;contents:Record<string,any>;port:MapLinkPort|null;attach:(scope:any)=>void};
const modes=[['continuous','连续值'],['classes','分类转移'],['coverage','矢量覆盖']];
const rectangle=([w,s,e,n]:Extent):Point[]=>[[w,s],[e,s],[e,n],[w,n]];
function coordinate(b:Extent,x:number,y:number):Point{
 const [w,s,e,n]=b;
 // Invert the ellipsoidal cylindrical equal-area projection by bisection.
 const k=0.0818191908426;
 const q=(deg:number)=>{const t=Math.sin(deg*Math.PI/180);return t/(1-k*k*t*t)+Math.atanh(k*t)/k};
 const target=q(n)+(q(s)-q(n))*y;
 let a=s,c=n;
 for(let i=0;i<40;i++){const m=(a+c)/2;if(q(m)<target)a=m;else c=m}
 return [w+(e-w)*x,(a+c)/2];
}
function download(zip:string){
 const url=URL.createObjectURL(new Blob([Uint8Array.from(atob(zip),c=>c.charCodeAt(0))],{type:'application/zip'}));
 const a=document.createElement('a');a.href=url;a.download='GeoSpace-study.zip';a.click();
 setTimeout(()=>URL.revokeObjectURL(url),30000);
}
export function AgentStudy({project,contents,port,attach}:Props){
 const raster=project.layers.filter(l=>contents[l.id]?.kind==='raster');
 const vectors=project.layers.filter(l=>contents[l.id]?.kind==='vector');
 const inputs=raster.length?raster:vectors;
 const key='geospace:study:'+project.id;
 const [saved,save]=useState<any[]>(()=>{try{return JSON.parse(localStorage.getItem(key)||'[]')}catch{return []}});
 const [form,set]=useState<any>({mode:raster.length?'continuous':'coverage',layers:inputs.slice(0,2).map(l=>l.id),bands:[1,1],tolerance:0});
 const native=form.resolution==='native';
 const [report,show]=useState<any>();
 const [includeProject,include]=useState(false);
 const [error,fail]=useState('');
 const [busy,wait]=useState('');
 const [view,switchView]=useState('difference'),[swipe,move]=useState(50);
 const [vertices,draw]=useState<Point[]>([]);
 const [drawing,pen]=useState(false);
 const [zoom,magnify]=useState(1);
 const job=useRef<AbortController>();
 useEffect(()=>()=>job.current?.abort(),[]);
 const patch=(diff:any,replace=false)=>{
  job.current?.abort();wait('');fail('');set(replace?diff:{...form,...diff,versions:undefined});show(null);draw([]);pen(false)
 };
 function capture(){
  try{
   if(!port?.canvas)throw Error('请在二维地图模式下捕获视口。三维模式可直接在差异图上绘制范围。');
   patch({polygon:rectangle(port.canvas.sample('viewport').view.extent)})
  }catch(e:any){fail(e.message)}
 }
 const features=contents[form.boundary]?.geojson?.features||[];
 const dates=form.dates||['',''];
 async function run(action:string,source=form){
   const req={...source,action,include_project:action==='bundle'&&includeProject};
   if(req.dates?.some(Boolean)&&!req.dates.every(Boolean)){fail('请填写完整的研究起止日期');return}
   if(!req.dates?.some(Boolean))delete req.dates;
   if(!req.layers.length||req.layers.some((id:string)=>!id)){fail('请选择输入图层');return}
   if(action!=='inspect'&&req.layers.length!==2){fail('比较需要 A 和 B 两项输入');return}
   if(action==='bundle')req.versions=report.versions;
   job.current?.abort();const ctrl=new AbortController();job.current=ctrl;wait(action);fail('');
   try{
    const value=await api('POST','/v1/projects/'+project.id+'/spatial-study',req,ctrl.signal,600000);
    if(ctrl.signal.aborted)return;
    if(action==='bundle'){download(value.zip);return}
    show(value);set({...value.parameters,versions:value.versions});draw([]);pen(false);magnify(1);
   }catch(e:any){if(!ctrl.signal.aborted)fail(e.message)}
   finally{if(!ctrl.signal.aborted)wait('')}
 }
 function archive(){
  const form=document.createElement('form');
  form.method='post';form.target='_blank';form.rel='noopener';form.action='/api/agent/native/'+project.id;
  const input=document.createElement('input');input.type='hidden';input.name='study';
  input.value=JSON.stringify({...report.parameters,versions:report.versions});
  form.append(input);document.body.append(form);form.submit();form.remove()
 }
 function remember(){
  try{
   const items=[{...form,versions:report.versions},...saved].slice(0,20);
   localStorage.setItem(key,JSON.stringify(items));save(items)
  }catch{fail('本机存储不足，请下载研究包')}
 }
 const m=report?.metrics;
 const image=(index:number)=><img alt={['输入 A','输入 B','变化区域'][index]} draggable={false} src={'data:image/png;base64,'+report.images[index]}/>;
 return <>
 <h2>空间比较</h2>
 <p>选择两个时相或方案。统计基于共同网格，源数据保持不变。</p>
 <StudyFlow project={project} blocked={!!busy||drawing} current={report&&{...report.parameters,versions:report.versions}} edit={v=>patch(v,true)} view={v=>run('compare',v)}/>
 <div className="ga-bar">{modes.map(([id,name])=><button key={id} aria-pressed={form.mode===id} onClick={()=>patch({mode:id,tolerance:0,resolution:id==='coverage'?'preview':form.resolution})}>{name}</button>)}</div>
 {form.mode!=='coverage'&&<div className="ga-bar">
 <button aria-pressed={!native} onClick={()=>patch({resolution:'preview'})}>快速预览</button>
 <button aria-pressed={native} onClick={()=>patch({resolution:'native'})}>原始分辨率</button>
 <small>{native?'同网格逐块计算 · 手绘范围请先在快速预览中选取':'等面积采样 · 最长边 384 格'}</small></div>}
 <div className="ga-fields">{['A','B'].map((name,i)=><label key={name}>输入 {name}
  <select value={form.layers[i]||''} aria-label={'输入 '+name} onChange={e=>{const layers=[...form.layers];layers[i]=e.target.value;patch({layers})}}>
   <option value="">选择图层</option>{project.layers.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}
  </select>
  {form.mode!=='coverage'&&<input type="number" min="1" aria-label={'波段 '+name} value={form.bands[i]} onChange={e=>{const bands=[...form.bands];bands[i]=+e.target.value;patch({bands})}}/>}
 </label>)}
 {form.mode==='continuous'&&<label>变化容差<input min="0" type="number" value={form.tolerance} onChange={e=>patch({tolerance:+e.target.value})}/></label>}</div>
 <details open={!!form.boundary||!!form.polygon||!!form.dates}><summary>研究范围与时段 {form.polygon?'· 已冻结 '+form.polygon.length+' 个顶点':''}</summary>
 <div className="ga-fields">
 <label>行政区或面边界<select value={form.boundary||''} onChange={e=>patch({boundary:e.target.value||undefined,feature:undefined})}><option value="">不限</option>
 {vectors.filter(l=>contents[l.id]?.geojson?.features?.some((f:any)=>/Polygon$/.test(f.geometry?.type))).map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</select></label>
 {form.boundary&&<label>指定区域<select value={form.feature??''} onChange={e=>patch({feature:e.target.value===''?undefined:+e.target.value})}><option value="">全部面要素</option>{features.slice(0,3000).map((f:any,i:number)=><option key={i} value={i}>{i+1} · {String(f.properties?.name??f.properties?.名称??f.properties?.NAME??'面要素')}</option>)}</select></label>}
 {['开始','结束'].map((v,i)=><label key={v}>{v}日期<input type="date" value={dates[i]} onChange={e=>{const next=[...dates];next[i]=e.target.value;patch({dates:next})}}/></label>)}
 </div>
 <button onClick={capture}>冻结二维视口</button>
 <button onClick={()=>patch({polygon:undefined,boundary:undefined,feature:undefined,dates:undefined})}>清除范围与日期</button>
 <small>日期作为研究标签。绘制范围请先运行比较。</small></details>
 <div className="ga-bar">
 <button disabled={!!busy} onClick={()=>run('inspect')}>数据预检</button>
 <button className="ga-primary" disabled={!!busy} onClick={()=>run('compare')}>运行比较</button>
 {busy&&<button onClick={()=>{job.current?.abort();wait('')}}>取消等待</button>}
 {report&&<button disabled={!!busy||drawing} onClick={()=>attach({...report.parameters,versions:report.versions})}>引用到对话</button>}
 </div>
 {error&&<p role="alert">{error}</p>}
 {report&&<details open={!m}><summary>预检记录 · {report.issues.length} 项提示</summary>
 {report.layers.map((l:any,i:number)=><p key={i}>{l.name} · {l.crs} · {l.kind==='raster'?l.size.join(' × ')+' · 分辨率 '+l.resolution.map((x:number)=>x.toPrecision(4)).join(' × ')+' · 波段 '+(l.band??'不可用')+' · '+(l.unit||'单位未知')+' · NoData '+(l.nodata??'未声明'):l.features+' 个要素'}</p>)}
 {report.issues.map((v:string,i:number)=><p key={i}>{v}</p>)}</details>}
 {m&&<>
 <div className="ga-summary" role="status"><div>共同有效像元<strong>{m.valid.toLocaleString()}</strong></div><div>变化像元<strong>{m.changed.toLocaleString()}</strong></div><div>变化比例<strong>{m.changed_pct.toFixed(2)}%</strong></div>{m.mean_delta!=null&&<div>平均变化 B − A<strong>{m.mean_delta.toPrecision(5)}</strong></div>}</div>
 {m.increased!=null&&<p>增加 {m.increased.toLocaleString()} · 减少 {m.decreased.toLocaleString()} · 容差内 {(m.valid-m.changed).toLocaleString()}。{form.mode==='continuous'&&form.tolerance===0?'零容差计入所有非零差值，不能据此判定统计显著性。':''}</p>}
 <div className="ga-bar">{[['difference','差异图'],['swipe','卷帘'],['a','A'],['b','B']].map(([id,label])=><button key={id} aria-pressed={view===id} onClick={()=>switchView(id)}>{label}</button>)}
 <button onClick={()=>magnify(Math.min(4,zoom+1))}>放大</button><button onClick={()=>magnify(1)}>原始视图</button>
 <button disabled={native} aria-pressed={drawing} onClick={()=>{pen(!drawing);draw([])}}>绘制范围</button></div>
 {drawing&&<div>在图上依次点击顶点，重算后更新统计和交付内容。<button onClick={()=>draw(vertices.slice(0,-1))}>退回一点</button>
 <button disabled={!!busy||vertices.length<3} onClick={()=>run('compare',{...form,polygon:vertices.map(([x,y])=>coordinate(report.grid.bounds_wgs84,x,y))})}>按选区重算</button></div>}
 <div className="ga-scroll"><div className="ga-image" style={{width:Math.min(460,report.grid.width*1.5)*zoom,aspectRatio:report.grid.width+'/'+report.grid.height,cursor:drawing?'crosshair':'default'}}
 onClick={e=>{if(!drawing||vertices.length>=256)return;const rect=e.currentTarget.getBoundingClientRect();draw([...vertices,[(e.clientX-rect.left)/rect.width,(e.clientY-rect.top)/rect.height]])}}>
 {image(view==='difference'?2:view==='a'?0:1)}
 {view==='swipe'&&<div style={{clipPath:'inset(0 '+(100-swipe)+'% 0 0)'}}>{image(0)}</div>}
 <svg viewBox="0 0 100 100" preserveAspectRatio="none">{view==='swipe'&&<path d={'M'+swipe+' 0v100'} stroke="white" strokeWidth=".55"/>}
 <polygon points={vertices.map(([x,y])=>x*100+','+y*100).join(' ')} fill="#007aff30" stroke="#0052bd" strokeWidth=".65"/>
 {vertices.map(([x,y],i)=><circle key={i} cx={100*x} cy={100*y} r="1" fill="#0052bd"/>)}</svg>
 </div></div>
 {view==='swipe'&&<input style={{width:'100%'}} aria-label="卷帘位置" type="range" value={swipe} onChange={e=>move(+e.target.value)}/>}
 <p>{view==='difference'?(form.mode==='classes'?'橙色为类别变化':'橙色增加，蓝色减少')+'，灰色不变。':'A 与 B 共享明暗范围。'} {report.grid.crs} · {report.grid.width} × {report.grid.height} · {report.grid.native?report.grid.blocks+' 块原始像元统计，图像为缩略图':'仅供初筛'}</p>
 {report.transitions&&<details><summary>类别转移矩阵 · 前 30 项</summary>{report.transitions.slice(0,30).map(([a,b,n]:number[],i:number)=><div key={i}>{a} → {b}　{n} 格</div>)}</details>}
 {!native&&<label><input type="checkbox" aria-label="附带工程" checked={includeProject} onChange={e=>include(e.target.checked)}/> 附带完整工程和源数据（压缩后限 12 MiB）</label>}
 <button disabled={!!busy||drawing} onClick={remember}>保存方案</button><button className="ga-primary" disabled={!!busy||drawing} onClick={()=>native?archive():run('bundle')}>{native?'下载原始网格成果包':'下载科研成果包'}</button>
 </>}
 {saved.length>0&&<details><summary>本机方案 · {saved.length}</summary>{saved.map((f,i)=><button key={i} onClick={()=>run('compare',f)}>复算 #{i+1} · {f.mode}</button>)}</details>}
 <label>从成果包载入 study.json<input type="file" accept=".json" onChange={async e=>{
  const file=e.target.files?.[0];if(!file)return;
  try{if(file.size>1024*1024)throw Error();const v=JSON.parse(await file.text());if(!v.versions||!v.parameters)throw Error();
   await run('compare',rebind(project,{...v.parameters,versions:v.versions}))}catch{fail('记录无效或输入版本无法唯一匹配，请核对当前工程')}
 }}/></label>
 </>
}
