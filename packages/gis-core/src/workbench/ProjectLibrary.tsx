import React,{useEffect,useRef,useState} from 'react';
import {api,download,type Project,type Content} from './api';
import {commonCrs,CrsName} from './crsNames';
import {fileEnvelope} from './file-import';

type Props={project:Project;contents:Record<string,Content>;initialFiles:File[];initialLayers:string[];onClose:()=>void;refresh:()=>Promise<void>};
type Item={path:string;version:number;bytes:number;trashed:boolean};
const bytes=(n:number)=>n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KB':(n/1048576).toFixed(1)+' MB';
const ext=/\.(geojson|json|gpkg|zip|gpx|kml|gml|fgb|shp|dbf|prj|cpg|shx|tiff?|dem|img|jp2|asc|txt|md|xlsx?|csv)$/i;
const base=(s:string)=>s.split('/').at(-1)!;
const options=(names:string[])=>names.map(k=><option key={k} value={k}>{k}</option>);

export function ProjectLibrary({project,contents,initialFiles,initialLayers,onClose,refresh}:Props){
 const dialog=useRef<HTMLDialogElement>(null),files=useRef<HTMLInputElement>(null),folder=useRef<HTMLInputElement>(null);
 const [inventory,setInventory]=useState<any>({files:[],results:[],removed:[],layers:[]});
 const [tab,setTab]=useState(initialLayers.length?'图层':'工作目录'),[query,setQuery]=useState('');
 const [item,setItem]=useState<Item>(),[info,setInfo]=useState<any>(),[versions,setVersions]=useState<any[]>([]);
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 const [layers,setLayers]=useState(initialLayers),[sublayers,setSubs]=useState<string[]>([]);
 const [form,setForm]=useState<any>({}),[report,setReport]=useState<any>(),[pending,setPending]=useState(initialFiles);
 const [path,setPath]=useState('记录/工作笔记.md'),[text,setText]=useState(''),[writing,setWriting]=useState(false);
 const url='/v1/projects/'+project.id+'/library';
 const request=(action:string,extra:any={})=>api('POST',url,{action,...extra},undefined,60000);
 const reload=async()=>{const next=await request('list');setInventory(next);return next;};
 useEffect(()=>{
   const d=dialog.current!;
   d.showModal();
   void reload().catch(e=>setError(e.message));
   return ()=>d.close();
 },[]);
 async function run(fn:()=>Promise<any>){
   if(busy)return;
   setBusy(true);setError('');setMessage('');
   try{await fn();}catch(e:any){setError(e.message);await reload().catch(()=>{});}finally{setBusy(false);}
 }
 const live:Item[]=inventory.files.filter((f:Item)=>!f.trashed),removed:Item[]=inventory.files.filter((f:Item)=>f.trashed);
 const vectors=project.layers.filter(l=>contents[l.id]?.kind==='vector');
 const target=contents[form.layer_id];
 const matches=(s:string)=>s.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase());
 const key=item?{path:item.path,version:item.version}:{};
 const groups=new Map<string,Item[]>();
 for(const f of live.filter(f=>matches(f.path))){
   const parent=f.path.slice(0,f.path.lastIndexOf('/')+1)||'工程根目录';
   groups.set(parent,[...(groups.get(parent)||[]),f]);
 }
 function field(k:string,label:string,items:string[]){
   return <label>{label}<select value={form[k]||''} onChange={e=>{setForm({...form,[k]:e.target.value});setReport(null);}}>
     <option value="">请选择</option>{options(items)}</select></label>;
 }
 async function select(f:Item,params:any={}){
   setWriting(false);setItem(f);setReport(null);setInfo(null);setVersions([]);setForm(params);
   const ref={path:f.path,version:f.version};
   setVersions((await request('history',ref)).versions);
   if(/\.(dbf|shx|cpg|prj)$/i.test(f.path)){setMessage('配套文件随同名 SHP 一起读取。');return;}
   const result=await request('preview',{...ref,...params});
   setInfo(result);setForm({...params,...(result.sheet?{sheet:result.sheet}:{})});
   setSubs(result.layers?.length===1?[result.layers[0].name]:[]);
 }
 async function update(action:string,extra:any){
   const result=await request(action,extra);
   await reload();await refresh();
   setMessage(result.count?'完成 · '+result.count+' 个要素':'已完成');
   return result;
 }
 function saveLocal(blob:Blob,name:string){
   const url=URL.createObjectURL(blob),a=document.createElement('a');
   a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),15000);
 }
 async function upload(){
   const failures:string[]=[];
   let success=0;
   for(const file of pending){
     const name=file.webkitRelativePath||file.name;
     try{
       setMessage('正在保存 '+name);
       const v=live.find(f=>f.path===name)?.version||0;
       const {content_base64}=await fileEnvelope(file,new AbortController().signal);
       await request('write',{path:name,content_base64,version:v});
       success++;
     }catch(e:any){failures.push(name+' · '+e.message);}
   }
   const next=await reload();
   setPending([]);setMessage('已保存 '+success+' 个文件');
   if(failures.length)setError(failures.join('\n'));
   if(success===1&&pending.length===1){
     const f=next.files.find((f:Item)=>f.path===(pending[0].webkitRelativePath||pending[0].name));
     if(f)await select(f);
   }
 }
 function choose(list:FileList|null){
   const all=Array.from(list||[]);
   const allowed=all.filter(f=>ext.test(f.name)&&!(f.webkitRelativePath||f.name).split('/').some(k=>k.startsWith('.')));
   setPending(allowed);setError(allowed.length===all.length?'':'忽略了 '+(all.length-allowed.length)+' 个隐藏或不支持的文件');
   setTab('工作目录');
 }
 const crs=<label>源坐标系<select value={form.source_crs||''} onChange={e=>setForm({...form,source_crs:e.target.value||undefined})}>
   <option value="">{info?.kind==='table'?'请选择':'按文件声明'}</option>
   {[...commonCrs,['EPSG:32650','WGS84 / UTM 50N']].map(([code,label])=><option key={code} value={code}>{label}</option>)}</select></label>;
 const revision=inventory.revision;
 const args={...key,...form,revision};
 const folderInput=<input ref={folder} type="file" hidden aria-label="选择工程文件夹" multiple {...{webkitdirectory:''}} onChange={e=>{choose(e.currentTarget.files);e.target.value='';}}/>;
 const conflict=pending.filter(f=>live.some(l=>l.path===(f.webkitRelativePath||f.name))).length;
 return <dialog ref={dialog} className="gs-library" aria-label="工程资源管理器" onCancel={e=>{e.preventDefault();if(!busy)onClose();}}>
   <header><div><strong>工程资源管理器</strong><small>{project.name}　·　{bytes(inventory.storage_bytes||0)} 文件快照</small></div>
    <button disabled={busy} onClick={()=>void run(reload)}>刷新</button><button disabled={busy} onClick={onClose} aria-label="关闭工程资源">关闭</button></header>
   <fieldset disabled={busy}>
    <nav>{['工作目录','图层','分析成果','回收站'].map((n,i)=><button key={n} aria-pressed={tab===n} onClick={()=>{setTab(n);setQuery('');setReport(null);setMessage('');setError('');}}>
      {n}　{[live.length,inventory.layers.length,inventory.results.length,removed.length+inventory.removed.length][i]}</button>)}
      <input type="search" aria-label="筛选资源" value={query} placeholder="搜索名称或路径" onChange={e=>setQuery(e.target.value)}/></nav>
    {tab==='工作目录'&&<div className="gs-files">
      <aside>
       <div className="gs-file-row"><button onClick={()=>files.current?.click()}>添加文件</button><button onClick={()=>folder.current?.click()}>导入目录</button>
       <button onClick={()=>{setItem(undefined);setText('');setPath('记录/工作笔记.md');setWriting(true);}}>写笔记</button></div>
       <input hidden ref={files} aria-label="选择工程文件" type="file" multiple onChange={e=>{choose(e.target.files);e.target.value='';}}/>{folderInput}
       {[...groups].map(([dir,items])=><details key={dir} open><summary>{dir}　{items.length}</summary>
         {items.map(f=><button className="gs-file-entry" key={f.path} aria-pressed={f.path===item?.path} onClick={()=>void run(()=>select(f))}>
            <span>{base(f.path)}</span><small>v{f.version}　{bytes(f.bytes)}</small></button>)}</details>)}
       {!groups.size&&<p>添加表格、GIS 数据或工程笔记。</p>}
      </aside>
      <article>
       {!!pending.length?<><h3>确认导入 {pending.length} 个文件</h3>
         <p>选中文件将复制到当前工程，Agent 可读取副本。后续更改不会同步到本机目录。单个文件最多 16 MiB，大型影像请从地图添加。</p>
         <p>{conflict?conflict+' 个同名文件将新增版本，保留历史。':''}</p>
         <div className="gs-file-row"><button className="gs-primary" onClick={()=>void run(upload)}>保存至工程</button><button onClick={()=>setPending([])}>取消</button></div>
         {pending.map((f,i)=><p key={i}>{f.webkitRelativePath||f.name}　{bytes(f.size)}</p>)}</>:
        writing?<><h3>工程笔记</h3><input aria-label="笔记相对路径" value={path} onChange={e=>setPath(e.target.value)}/>
         <p><textarea aria-label="笔记内容" rows={12} value={text} onChange={e=>setText(e.target.value)}/></p>
         <button className="gs-primary" onClick={()=>void run(async()=>{await request('write',{path,text,version:path===item?.path?item.version:0});const next=await reload();await select(next.files.find((f:Item)=>f.path===path));})}>保存笔记</button></>:
        item?<><h3>{item.path}</h3>
          <div className="gs-file-row"><button onClick={()=>void run(async()=>{const r=await request('read',key);saveLocal(new Blob([Uint8Array.from(atob(r.content_base64),v=>v.charCodeAt(0))]),base(item.path));})}>下载副本</button>
          <button onClick={()=>void run(async()=>{if(window.confirm('移入回收站？已生成图层将保留。')){await update('trash',{...key,confirm:true});setItem(undefined);}})}>移入回收站</button>
          <details><summary>版本历史 · {versions.length}</summary>{versions.map(v=><p key={v.version}>v{v.version}　{v.created.slice(0,16).replace('T',' ')} UTC　{bytes(v.bytes)}
            {v.version!==item.version&&<button onClick={()=>void run(async()=>{const r=await update('rollback',{...key,previous:v.version});await select(r);})}>还原为新版本</button>}</p>)}</details></div>
          {info?.kind==='publication'&&<p>制图成果 · {info.format.toUpperCase()} · 可下载至本机</p>}
          {info?.kind==='text'&&<><pre>{info.text}</pre>{item.bytes<20000&&<button onClick={()=>{setText(info.text);setPath(item.path);setWriting(true);}}>编辑笔记</button>}</>}
          {/\.csv$/i.test(item.path)&&<div className="gs-file-row"><label>编码<select value={form.encoding||'utf-8-sig'} onChange={e=>void run(()=>select(item,{...form,encoding:e.target.value}))}><option value="utf-8-sig">UTF-8</option><option value="gb18030">GBK / GB18030</option></select></label>
          <label>分隔符<select value={form.delimiter||','} onChange={e=>void run(()=>select(item,{...form,delimiter:e.target.value}))}><option value=",">逗号</option><option value=";">分号</option><option value={'\t'}>制表符</option></select></label></div>}
          {!info&&/\.xlsx?$/i.test(item.path)&&<label>工作表名称<input value={form.sheet||''} onChange={e=>setForm({...form,sheet:e.target.value})}/><button onClick={()=>void run(()=>select(item,form))}>重新读取</button></label>}
          {!!info?.sheets?.length&&<label>工作表<select value={form.sheet} onChange={e=>void run(()=>select(item,{sheet:e.target.value}))}>{options(info.sheets)}</select></label>}
          {info?.kind==='table'&&<>
           <h4>表格预览　{info.count} 行 · {info.fields.length} 列</h4>
           <div className="gs-file-grid"><table><thead><tr>{info.columns.map((col:any)=><th key={col.name}>{col.name}<small>{col.type} · 空值 {col.nulls} · 重复 {col.duplicates}</small></th>)}</tr></thead>
           <tbody>{info.preview.map((row:any[],i:number)=><tr key={i}>{row.map((v,j)=><td key={j}>{v==null?'—':String(v)}</td>)}</tr>)}</tbody></table></div>
           <h4>属性连接</h4>
           <div className="gs-file-row"><label>目标图层<select aria-label="连接目标图层" value={form.layer_id||''} onChange={e=>{setForm({...form,layer_id:e.target.value,left_key:undefined});setReport(null);}}>
            <option value="">请选择</option>{vectors.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</select></label>
            {field('left_key','图层字段',target?.descriptor?.fields?.map((f:any)=>f.name)||[])}{field('right_key','表格字段',info.fields)}
            <button disabled={!form.left_key||!form.right_key} onClick={()=>void run(async()=>setReport({...await request('join_preview',args),revision}))}>检查连接</button></div>
           {report&&<><p>匹配 {report.matched}　未匹配 {report.unmatched}　空键 {report.right_nulls+report.left_nulls}　重复键 {report.duplicate_keys}　展开后 {report.expanded_rows} 行</p>
             <div className="gs-file-row"><label>重复键<select value={form.duplicates||'error'} onChange={e=>setForm({...form,duplicates:e.target.value})}>
               <option value="error">遇到重复停止</option><option value="first">使用首条</option><option value="expand">一对多展开</option></select></label>
               <label>前缀<input value={form.prefix??'tbl_'} onChange={e=>setForm({...form,prefix:e.target.value})}/></label>
               <button className="gs-primary" disabled={report.revision!==revision||!!report.duplicate_keys&&(!form.duplicates||form.duplicates==='error')} onClick={()=>void run(()=>update('join',{...args,name:base(item.path)+' · 连接'}))}>生成连接图层</button></div></>}
           <h4>XY 转点</h4>
           <div className="gs-file-row">{field('x','X / 经度',info.fields)}{field('y','Y / 纬度',info.fields)}{crs}
             <button disabled={!form.x||!form.y||!form.source_crs} onClick={()=>void run(()=>update('xy',args))}>生成点图层</button></div>
          </>}
          {['vector','raster'].includes(info?.kind)&&<>
           <p>{info.driver||'矢量数据'}　{info.width&&info.width+' × '+info.height} {info.crs&&<CrsName code={info.crs}/>}</p>
           {info.layers&&<><button onClick={()=>setSubs(info.layers.map((l:any)=>l.name))}>全选子图层</button>{info.layers.map((l:any)=><p key={l.name}><label>
             <input type="checkbox" checked={sublayers.includes(l.name)} onChange={e=>setSubs(e.target.checked?[...sublayers,l.name]:sublayers.filter(n=>n!==l.name))}/>{l.name} · {l.geometry_type} · {l.feature_count} 个要素 {l.crs&&<CrsName code={l.crs}/>}</label></p>)}</>}
           <div className="gs-file-row">{crs}<label><input type="checkbox" checked={!!form.repair_geometry} onChange={e=>setForm({...form,repair_geometry:e.target.checked})}/>修复异常几何</label>
           <button className="gs-primary" disabled={!!info.layers&&!sublayers.length} onClick={()=>void run(async()=>{
             const log:string[]=[];const failed:string[]=[];
             for(const layer of info.layers?sublayers:[undefined]){
               try{await request('import',{...args,layer:layer==='input'?undefined:layer});log.push((layer||item.path)+' 已加入');}
               catch(e:any){failed.push((layer||item.path)+' · '+e.message);}
             }
             await reload();await refresh();setMessage(log.join('，'));setError(failed.join('\n'));
           })}>加入地图</button></div>
          </>}
        </>:<><h3>选择文件查看内容</h3><p>普通表可以直接连接属性，带有坐标的表可以生成点图层。选择 GeoPackage 或 GPX 后可一次加入多个子图层。</p>
        <p>工程只保存经你确认的文件副本。Agent 可以按相对路径查找资料、读取表格、保存分析笔记和成果。</p></>}
      </article>
    </div>}
    {tab==='图层'&&<article>
      <div className="gs-file-row"><button onClick={()=>setLayers(inventory.layers.filter((l:any)=>matches(l.name)).map((l:any)=>l.id))}>选择筛选结果</button>
       <button onClick={()=>setLayers([])}>清空</button><strong>已选 {layers.length} 层</strong>
       {(['show','hide','rename','remove'] as const).map((op,i)=><button key={op} disabled={!layers.length} onClick={()=>void run(async()=>{
          const name=op==='rename'?window.prompt('批量命名，自动添加序号')?.trim():undefined;
          if(op==='rename'&&!name||op==='remove'&&!window.confirm('将所选 '+layers.length+' 个图层移入回收站？'))return;
          await update('batch',{revision,operation:op,layer_ids:layers,confirm:op==='remove',name});setLayers([]);
       })}>{['显示','隐藏','批量命名','移入回收站'][i]}</button>)}
       <button disabled={!layers.length} onClick={()=>void run(async()=>{for(const l of inventory.layers.filter((l:any)=>layers.includes(l.id)))await download('/v1/projects/'+project.id+'/layers/'+l.id+'/content',l.name+'.json');setMessage('已请求 '+layers.length+' 份文件，浏览器可能需要允许多文件下载');})}>批量下载</button>
      </div>
      {inventory.layers.filter((l:any)=>matches(l.name)).map((l:any)=><label className="gs-file-line" key={l.id}><input type="checkbox" checked={layers.includes(l.id)} onChange={e=>setLayers(e.target.checked?[...layers,l.id]:layers.filter(x=>x!==l.id))}/><strong>{l.name}</strong><small>{l.resource.kind==='artifact'?'分析成果':'源图层'} · {l.resource.version.slice(0,10)}</small></label>)}
    </article>}
    {tab==='分析成果'&&<article>{!inventory.results.length&&<p>运行分析后，成果会出现在这里。</p>}{inventory.results.filter((r:any)=>matches(r.name)).map((r:any)=><div className="gs-file-line" key={r.task_id}><strong>{r.name}</strong><small>{r.tool}</small>
     <button onClick={()=>void run(()=>download('/v1/artifacts/'+r.artifact_id,r.name+'.json'))}>下载</button>
     <button onClick={()=>void run(async()=>{const output=window.prompt('工程相对路径','成果/'+r.name.replaceAll('/','-')+(({FeatureCollection:'.geojson',RasterResult:'.tif',MapLayout:'.png'} as Record<string,string>)[r.kind]||'.json'));
       if(output)await update('save_result',{task_id:r.task_id,path:output});})}>存入工作目录</button></div>)}</article>}
    {tab==='回收站'&&<article>{!removed.length&&!inventory.removed.length&&<p>回收站为空</p>}
     {removed.filter(f=>matches(f.path)).map(f=><div className="gs-file-line" key={f.path}><strong>{f.path}</strong><button onClick={()=>void run(()=>update('restore',{path:f.path,version:f.version,confirm:true}))}>还原文件</button></div>)}
     {inventory.removed.filter((l:any)=>matches(l.name)).map((l:any)=><div className="gs-file-line" key={l.bin_id}><strong>{l.name}</strong><button onClick={()=>void run(()=>update('restore_layer',{revision,bin_id:l.bin_id}))}>还原图层</button></div>)}
    </article>}
   </fieldset>
   <footer aria-live="polite">{error&&<span role="alert" className="gs-error">{error}</span>}{busy?'正在处理…':message||(!error?'工程副本与本机文件相互独立。':'')}</footer>
 </dialog>;
}
