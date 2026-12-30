import React,{useEffect,useMemo,useState} from 'react';
import {api,type Task} from './api.ts';
import {chartKinds,draft,example,multi,numeric,panel,readTable,type Table,type Draft,type Kind} from './figureSpec.ts';

type Source = {table:Table;title:string;id:string};
const letter=(i:number)=>'('+String.fromCharCode(97+i)+')';
const themes = [
  ['ocean','海洋蓝','#205988'],['earth','自然地理','#216759'],
  ['accessible','色觉友好','#0072b2'],['ink','灰度印刷','#333333']
];
function save(blob:Blob,name:string){
  const anchor=document.createElement('a');
  anchor.href=URL.createObjectURL(blob);anchor.download=name;anchor.click();
  setTimeout(()=>URL.revokeObjectURL(anchor.href),30000);
}
function choices(names:string[]){return names.map(k=><option key={k} value={k}>{k}</option>);}
function dataDraft(table:Table,id:string,text:string,title:string){
  if(!Array.isArray(table?.columns)||!Array.isArray(table.rows)||!table.rows.length||!numeric(table).length)
    throw Error('这项成果没有可用的数值表，请选择统计报告。');
  return draft(table,id,text,title);
}
function message(e:unknown){return e instanceof Error?e.message:'无法生成图件';}
export function FigureStudio({tasks,source,active}:{tasks:Task[];source?:Source;active:boolean}){
  const [items,setItems]=useState<Draft[]>(()=>[source?draft(source.table,source.id,'',source.title):draft(readTable(example),'demo',example,'模拟湿地 · 分区比较')]);
  const [index,setIndex]=useState(0);
  const [sheet,setSheet]=useState({width:85,height:96,columns:2,palette:'ocean',family:'sans',shared:false,signed:false,font:8,stroke:1.2,dpi:300});
  const [error,setError]=useState(''),[url,setUrl]=useState(''),[pending,setPending]=useState(false);
  const [busy,setBusy]=useState(false),[loading,setLoading]=useState(false);
  const [input,setInput]=useState(''),[issue,setIssue]=useState('');
  const current=items[index];
  const metrics=useMemo(()=>numeric(current.table),[current.table]);
  const maps=tasks.filter(t=>t.status==='succeeded'&&t.artifact_id&&['map.thematic','map.raster'].includes(t.request.tool_id));
  const reports=tasks.filter(t=>t.status==='succeeded'&&t.artifact_id&&!t.request.tool_id.startsWith('map.'));
  const kind=current.kind;
  const matrix=['matrix','correlation','detector'].includes(kind);
  const update=(props:Partial<Draft>)=>setItems(list=>list.map((p,i)=>i===index?{...p,...props}:p));
  const resize=(width:number,height:number)=>setSheet(s=>({...s,width,height}));
  function select(i:number){setIndex(i);setIssue('');setInput('');}
  function add(map=false){
    const n=items.length+1;
    const item=map?{...draft({columns:[],rows:[]},maps[0]?.artifact_id||''),kind:'map' as Kind}:
      kind==='map'?draft(readTable(example),'demo',example,'模拟湿地 · 分区比较'):{...current,title:'',kind:kind==='bars'?'histogram' as Kind:kind,xlabel:'',ylabel:''};
    setItems([...items,item]);select(n-1);
    setSheet(s=>({...s,width:180,columns:2,height:[0,96,100,190,190,261,261][n]}));
  }
  function move(offset:number){
    const j=index+offset,next=items.slice();
    [next[index],next[j]]=[next[j],next[index]];setItems(next);select(j);
  }
  async function choose(id:string){
    if(!id)return;
    setLoading(true);setIssue('');
    try{
      if(id==='demo')update(draft(readTable(example),'demo',example,'模拟湿地 · 分区比较'));
      else{
        const artifact=await api('GET','/v1/artifacts/'+id);
        const report=artifact.metadata?.report||artifact;
        update(dataDraft(report,id,'',reports.find(t=>t.artifact_id===id)?.request.output_name||''));
      }
      setInput('');
    }catch(e){setIssue(message(e));}finally{setLoading(false);}
  }
  function changeKind(k:Kind){
    if(k==='map'){update({kind:k,title:'',source:maps[0]?.artifact_id||''});return;}
    const base=kind==='map'?draft(readTable(example),'demo',example,'模拟湿地'):current;
    const nums=numeric(base.table);
    const fields=multi(k)?nums.slice(0,Math.min(4,nums.length)):k==='scatter'?nums.slice(1,2):base.fields.slice(0,1);
    if(['detector','seasonal','shap'].includes(k))resize(180,110);
    update({...base,kind:k,fields,x:k==='scatter'?nums[0]:'',lower:'',upper:'',xlabel:'',ylabel:'',error:'',
      title:base.source==='demo'?'模拟湿地 · '+chartKinds[k]:base.title});
  }
  const canShare=items.filter(i=>i.kind==='map').length>=2;
  const spec=useMemo(()=>{
    try{
      if(sheet.width*sheet.height*(sheet.dpi/25.4)**2>20000000)throw Error('超过 2000 万像素，请缩小图幅或降低 DPI。');
      if(sheet.width<60||sheet.width>320||sheet.height<45||sheet.height>420)throw Error('请检查图幅尺寸。');
      return {body:{...sheet,shared:sheet.shared&&canShare,panels:items.map(panel)},error:''};
    }catch(e){return {error:message(e),body:null};}
  },[items,sheet]);
  async function render(fmt:string,signal?:AbortSignal){
    const reply=await api('POST','/v1/figures',{...spec.body,fmt,...(signal?{dpi:120}:{})},signal,90000);
    if(reply.encoding!=='base64')throw Error('GIS 服务未返回图件');
    return new Blob([Uint8Array.from(atob(reply.data),c=>c.charCodeAt(0))],{type:reply.media_type});
  }
  useEffect(()=>{
    setUrl('');setError('');setPending(false);
    if(!active||!spec.body)return;
    const controller=new AbortController();
    let link='';
    setPending(true);
    const timer=setTimeout(async()=>{
      try{
        const blob=await render('png',controller.signal);
        if(!controller.signal.aborted){link=URL.createObjectURL(blob);setUrl(link);}
      }catch(e){if(!controller.signal.aborted)setError(message(e));}
      finally{if(!controller.signal.aborted)setPending(false);}
    },420);
    return ()=>{clearTimeout(timer);controller.abort();if(link)URL.revokeObjectURL(link);};
  },[active,spec]);
  async function download(fmt:string){
    setBusy(true);setError('');
    try{save(await render(fmt),'GeoSpace-'+sheet.width+'mm.'+fmt);}
    catch(e){setError(message(e));}finally{setBusy(false);}
  }
  const field=(key:'xlabel'|'ylabel'|'title',name:string)=><label>{name}<input value={current[key]} maxLength={100} placeholder="自动" onChange={e=>update({[key]:e.target.value})}/></label>;
  const num=(key:'width'|'height'|'font'|'stroke',name:string,min:number,max:number,step=1)=><label>{name}<input type="number" value={sheet[key]||''} min={min} max={max} step={step} onChange={e=>setSheet({...sheet,[key]:Number(e.target.value)})}/></label>;
  return <div className="gs-studio">
    <div className="gs-studio-settings">
      <fieldset disabled={loading||busy}>
        <legend>画布与排版</legend>
        <div className="gs-studio-row">
          <button onClick={()=>resize(85,96)}>单栏 85</button><button onClick={()=>resize(180,items.length>4?261:items.length>2?190:110)}>双栏 180</button>
          <button onClick={()=>resize(210,297)}>A4</button>
        </div>
        <div className="gs-studio-pair">{num('width','宽度 mm',60,320)}{num('height','高度 mm',45,420)}
          {num('font','字号 pt',6,14,.5)}{num('stroke','线宽 pt',.4,3,.1)}
          <label>每行子图<select value={sheet.columns} onChange={e=>setSheet({...sheet,columns:+e.target.value})}>{[1,2,3].map(n=><option key={n}>{n}</option>)}</select></label>
          <label>分辨率<select value={sheet.dpi} onChange={e=>setSheet({...sheet,dpi:+e.target.value})}><option value={300}>300 DPI</option><option value={600}>600 DPI</option></select></label>
        </div>
        <label>西文字体<select value={sheet.family} onChange={e=>setSheet({...sheet,family:e.target.value})}><option value="sans">无衬线</option><option value="serif">衬线 · DejaVu Serif</option></select></label>
        {canShare&&<label><input type="checkbox" checked={sheet.shared} onChange={e=>setSheet({...sheet,shared:e.target.checked})}/> 同分级或同范围连续地图共用页底图例</label>}
        <div className="gs-studio-row">{themes.map(([id,label,color])=><button key={id} aria-pressed={sheet.palette===id} onClick={()=>setSheet({...sheet,palette:id})}><i style={{backgroundColor:color}}/>{label}</button>)}</div>
      </fieldset>
      <fieldset disabled={loading||busy}>
        <legend>子图 · {items.length} / 6</legend>
        <div className="gs-studio-row">{items.map((item,i)=><button key={i} aria-pressed={i===index} onClick={()=>select(i)}>{letter(i)} {chartKinds[item.kind]}</button>)}</div>
        <div className="gs-studio-row">
          <button disabled={items.length>=6} onClick={()=>add()}>＋ 统计图</button>
          <button disabled={!maps.length||items.length>=6} onClick={()=>add(true)}>＋ 地图</button>
          <button disabled={!index} onClick={()=>move(-1)}>前移</button><button disabled={index===items.length-1} onClick={()=>move(1)}>后移</button>
          <button disabled={items.length===1} onClick={()=>{setItems(items.filter((_,i)=>i!==index));select(Math.max(0,index-1));}}>移除</button>
        </div>
        <label>图形类型<select value={kind} onChange={e=>changeKind(e.target.value as Kind)}>{Object.entries(chartKinds).map(([value,label])=><option value={value} key={value} disabled={value==='map'&&!maps.length}>{label}</option>)}</select></label>
        {kind==='map'?<>
          <label>工程成图<select value={current.source} onChange={e=>update({source:e.target.value})}>{maps.map(t=><option key={t.id} value={t.artifact_id!}>{t.request.output_name||t.id}</option>)}</select></label>
          <p>组合图使用已保存的 PNG。旧图中的装饰无法移除，请先用新版论文预设重新制图。</p>
        </>:<>
          <label>数据来源<select value={current.source} onChange={e=>void choose(e.target.value)}>
            <option value="demo">模拟湿地 · 示例数据</option>
            {!current.source&&<option value="">自定义表格</option>}
            {current.source&&current.source!=='demo'&&!reports.some(t=>t.artifact_id===current.source)&&<option value={current.source}>当前统计报告</option>}
            {reports.map(t=><option value={t.artifact_id!} key={t.id}>{t.request.output_name||t.request.tool_id}</option>)}
          </select></label>
          <details><summary>粘贴表格 · 当前 {current.table.rows.length} 行</summary>
            <textarea key={index} aria-label="表格数据" rows={6} value={input} onChange={e=>setInput(e.target.value)} placeholder={current.text||"请从 Excel 复制含列名的表格"}/>
            <p>首行为列名，制表符或英文逗号分隔，不支持引号转义。空值保留为缺失。</p>
            <button disabled={!input} onClick={()=>{try{update(dataDraft(readTable(input),'',input,''));setIssue('');setInput('');}catch(e){setIssue(message(e));}}}>应用表格</button>
          </details>
          {issue&&<span role="alert" className="gs-error">{issue}</span>}
          {['line','scatter'].includes(kind)&&<label>横轴数值<select value={current.x} onChange={e=>update({x:e.target.value})}><option value="">{kind==='line'?'按原行顺序':'请选择'}</option>{choices(metrics)}</select></label>}
          {multi(kind)?<div><small>数值列 · 按勾选顺序绘制</small>
            <div className="gs-studio-row">{metrics.map(k=><button key={k} aria-pressed={current.fields.includes(k)} onClick={()=>update({fields:current.fields.includes(k)?current.fields.filter(f=>f!==k):[...current.fields,k]})}>{k}</button>)}</div>
          </div>:<label>数值列<select value={current.fields[0]||''} onChange={e=>update({fields:[e.target.value]})}><option value="" disabled>请选择</option>{choices(metrics)}</select></label>}
          {['bars','grouped','stacked','matrix','line'].includes(kind)&&!current.x&&<label>类别标签<select value={current.label} onChange={e=>update({label:e.target.value})}><option value="">行号</option>{choices(current.table.columns)}</select></label>}
          {kind==='bars'&&<>
            <label><input type="checkbox" checked={sheet.signed} onChange={e=>setSheet({...sheet,signed:e.target.checked})}/> 全页条形图按正负分色</label>
            <button onClick={()=>{update({order:'desc',limit:Math.min(50,current.table.rows.length),decimals:4,values:true});setSheet(s=>({...s,signed:true,palette:'earth',width:180,height:Math.min(320,Math.max(95,current.table.rows.length*6+32))}))}}>行政区增减排序 · 双栏</button>
            <label>对称误差幅度<select value={current.error} onChange={e=>update({error:e.target.value})}><option value="">不显示</option>{choices(metrics)}</select></label>
            <div className="gs-studio-pair"><label>排序<select value={current.order} onChange={e=>update({order:e.target.value})}><option value="report">表格顺序</option><option value="desc">降序</option><option value="asc">升序</option></select></label>
            <label>最多显示<input type="number" value={current.limit} min={1} max={50} onChange={e=>update({limit:+e.target.value})}/></label></div>
            <label><input type="checkbox" checked={current.values} onChange={e=>update({values:e.target.checked})}/> 显示数值</label>
          </>}
          {kind==='detector'&&<p>首先选择响应列，再选择已离散分层的因子编码。对角为单因子 q，其余为联合分层 q，按完整行计算。</p>}
          {kind==='shap'&&<p>仅选择已计算的 SHAP 值列。按完整行的绝对值均值排序。</p>}
          {kind==='seasonal'&&<label>每周期观测数<input type="number" min="2" max="365" value={current.period??12} onChange={e=>update({period:+e.target.value})}/>等间隔完整序列，至少两个周期。经典加法分解，各行分别缩放。</label>}
          {kind==='histogram'&&<label>组数 · 0 为自动规整刻度<input type="number" min={0} max={50} value={current.bins} onChange={e=>update({bins:+e.target.value})}/></label>}
          {kind==='scatter'&&<label><input type="checkbox" checked={current.regression} onChange={e=>update({regression:e.target.checked})}/> 最小二乘回归与均值 95% 置信带</label>}
          {(kind==='bars'||matrix)&&<label>小数位数<input type="number" min={0} max={6} value={current.decimals} onChange={e=>update({decimals:+e.target.value})}/></label>}
          {!matrix&&!['shap','seasonal'].includes(kind)&&<div className="gs-studio-pair">{field('xlabel','横轴名称')}{field('ylabel','纵轴名称')}
            <label>{kind==='bars'?'横轴':'纵轴'}下限<input type="number" value={current.lower} placeholder="自动" onChange={e=>update({lower:e.target.value})}/></label>
            <label>上限<input type="number" value={current.upper} placeholder="自动" onChange={e=>update({upper:e.target.value})}/></label></div>}
        </>}
        {field('title','子图标题')}
      </fieldset>
    </div>
    <div className="gs-studio-canvas">
      <div className="gs-studio-row"><strong>{sheet.width} × {sheet.height} mm · {sheet.dpi} DPI</strong>
        {['pdf','svg','png','tiff'].map(fmt=><button key={fmt} disabled={!url||busy||loading||!!input} onClick={()=>void download(fmt)}>{fmt.toUpperCase()}</button>)}
        <button disabled={!spec.body||busy||!!input} onClick={()=>save(new Blob([JSON.stringify(spec.body,null,2)],{type:'application/json'}),'figure-data.json')}>参数和数据</button>
      </div>
      <div className="gs-studio-paper">{url&&<img src={url} alt="学术组合图预览"/>}
        {pending&&<p role="status">正在排版…</p>}{(spec.error||error)&&<p role="alert" className="gs-error">{spec.error||error}</p>}
      </div>
      <div className="gs-studio-note" role="status">{busy?'正在导出…':input?'请应用粘贴的表格。':items.some(p=>p.source==='demo')?'含模拟数据，请替换后投稿。':'预览为 120 DPI，下载按所选分辨率输出。'}
        {items.some(i=>i.kind==='map')?' 地图子图为位图，清晰度取决于原图。':!maps.length?' 在专题地图中生成成图后可添加到此处。':''}
      </div>
    </div>
  </div>;
}
