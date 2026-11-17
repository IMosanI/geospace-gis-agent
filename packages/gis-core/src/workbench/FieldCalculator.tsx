import React,{useEffect,useRef,useState} from 'react';
import {api} from './api.ts';
import {attributeColumns,formatAttribute} from './attributeTable.mjs';
import {useFloatingWindow} from './useFloatingWindow.tsx';
import panelCss from './attribute-selection.css';

export function FieldCalculator({action,project,contents,editing,onClose,onApplied,onStart,onFinished}:any){
 const element=useRef<HTMLElement>(null),header=useFloatingWindow(element),alive=useRef(true),retry=useRef<any>(null);
 const layer=project.layers.find((item:any)=>item.id===action.layerId),content=contents[action.layerId];
 const fields:string[]=attributeColumns(content?.geojson?.features||[]);
 const [creating,setCreating]=useState(false),[field,setField]=useState(fields[0]||''),[type,setType]=useState('number'),[scope,setScope]=useState(action.indices.length?'selected':'all'),[mode,setMode]=useState('expression'),[expression,setExpression]=useState(''),[constant,setConstant]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[preview,setPreview]=useState<any>(null),[saved,setSaved]=useState<any>(null);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 const stale=!layer||['kind','id','version'].some(key=>layer.resource[key]!==action.resource[key]);
 const count=scope==='selected'?action.indices.length:content?.geojson?.features?.length||0;
 let formula=expression,localError='';
 if(mode==='constant'){
  if(type==='string')formula=JSON.stringify(constant);
  else if(type==='boolean')formula=constant||'null';
  else if(constant.trim()==='')localError='请输入数值，或使用表达式 null 写入空值';
  else if(!Number.isFinite(Number(constant)))localError='请输入有限数值';
  else formula=String(Number(constant));
 }
 if(!field.trim()||field!==field.trim())localError='请输入无首尾空格的字段名';
 else if(creating&&fields.includes(field))localError='新增字段已存在';
 else if(!creating&&!fields.includes(field))localError='请选择已有字段';
 else if(!formula.trim())localError='请输入计算表达式';
 else if(!count)localError='当前范围没有要素';
 const body={expected_resource:action.resource,field,field_type:type,new_field:creating,indices:scope==='selected'?action.indices:null,expression:formula},fingerprint=JSON.stringify(body);
 const ready=preview?.fingerprint===fingerprint;
 async function run(apply=false){
  if(busy||stale||editing||localError||apply&&!ready)return;
  if(retry.current?.fingerprint!==fingerprint)retry.current={fingerprint,key:crypto.randomUUID()};
  setBusy(true);setError('');const selectionToken=apply?onStart?.(project.id,action.layerId,action.resource):null;
  try{
   const result=await api('POST','/v1/projects/'+project.id+'/layers/'+action.layerId+'/calculate-field',{...body,request_key:retry.current.key,preview:!apply});
   if(!alive.current)return;
   if(apply){setSaved(result);await onApplied(result);}else setPreview({fingerprint,result});
  }catch(reason:any){if(alive.current)setError(reason.message);}finally{if(apply)onFinished?.(selectionToken);if(alive.current)setBusy(false);}
 }
 return <section ref={element} className="gs-tool gs-attribute-selection gs-field-calculator" role="dialog" aria-label="字段计算器" style={{right:16,top:90,width:500,height:580}}><style>{panelCss}</style>
  <header {...header}><span>字段计算器 · {layer?.name||'图层'}</span><button aria-label="关闭字段计算器" onClick={onClose}>×</button></header>
  <div className="gs-tool-fields"><fieldset disabled={busy||!!saved}>
   <label>目标<select aria-label="字段操作" value={creating?'new':'existing'} onChange={e=>{const next=e.target.value==='new';setCreating(next);setField(next?'':fields[0]||'');}}><option value="existing">修改已有字段</option><option value="new">新增字段</option></select></label>
   <label>字段名{creating?<input aria-label="新增字段名" maxLength={100} value={field} onChange={e=>setField(e.target.value)}/>:<select aria-label="目标字段" value={field} onChange={e=>setField(e.target.value)}><option value="">选择字段</option>{fields.map(name=><option key={name}>{name}</option>)}</select>}</label>
   <label>结果类型<select aria-label="计算结果类型" value={type} onChange={e=>{setType(e.target.value);setConstant('');}}><option value="number">数值</option><option value="string">文本</option><option value="boolean">布尔值</option></select></label>
   <label>计算范围<select aria-label="字段计算范围" value={scope} onChange={e=>setScope(e.target.value)}><option value="all">整个图层</option><option value="selected" disabled={!action.indices.length}>仅固定的选中要素（{action.indices.length}）</option></select></label>
   <p role="status">本次计算 {count} 个要素。选择与源版本在打开时固定。{creating&&'未计算的记录将填 NULL。'}</p>
   <label>计算方式<select aria-label="字段计算方式" value={mode} onChange={e=>setMode(e.target.value)}><option value="expression">表达式计算</option><option value="constant">批量赋固定值</option></select></label>
   {mode==='constant'?<label>固定值{type==='boolean'?<select aria-label="批量固定值" value={constant} onChange={e=>setConstant(e.target.value)}><option value="">NULL</option><option value="true">是 / true</option><option value="false">否 / false</option></select>:<input aria-label="批量固定值" type={type==='number'?'number':'text'} step="any" value={constant} onChange={e=>setConstant(e.target.value)}/>}</label>:<>
    <label>插入字段<select aria-label="插入表达式字段" value="" onChange={e=>{if(e.target.value)setExpression(value=>value+'field('+JSON.stringify(e.target.value)+')');}}><option value="">选择要读取的字段</option>{fields.map(name=><option key={name}>{name}</option>)}</select></label>
    <label>表达式<textarea aria-label="字段计算表达式" rows={3} spellCheck={false} value={expression} onChange={e=>setExpression(e.target.value)} placeholder={'coalesce(field("score"), 0) * 2'}/></label>
    <details><summary>表达式帮助</summary><p>使用 field("字段名") 读取原值；支持 + − * / // %、比较、and / or / not、条件表达式。NULL 为 null；布尔值为 true / false。</p><p>函数：coalesce、ifelse、round、abs、min、max、int、float、str、len、upper、lower、concat。不会隐式转换字段类型；除零、类型不符会阻止整批保存。</p></details>
   </>}
  </fieldset>
  {!saved&&(stale||editing||localError)&&<p role="alert">{stale?'图层数据已变化，请关闭并重新打开计算器。':editing?'请先保存或取消要素编辑。':localError}</p>}
  {error&&<p role="alert" className="gs-error">{error}</p>}
  {saved?<p role="status">已保存字段 {saved.field}，计算 {saved.changed_count} 个要素。</p>:ready&&<div className="gs-field-preview"><p>预览已核验全部 {preview.result.changed_count} 条；下方最多显示 20 条。保存后更新当前图层，原资源保留。</p><table><thead><tr><th>原始序号</th><th>原值</th><th>计算后</th></tr></thead><tbody>{preview.result.rows.map((row:any)=><tr key={row.index}><td>{row.index+1}</td><td>{formatAttribute(row.before)}</td><td>{formatAttribute(row.after)}</td></tr>)}</tbody></table></div>}
  </div><footer>{!saved&&<><button disabled={busy||stale||editing||!!localError} onClick={()=>void run(false)}>{busy?'正在处理…':'预览计算'}</button><button disabled={busy||stale||editing||!!localError||!ready} onClick={()=>void run(true)}>保存批量修改</button></>}<button onClick={onClose}>关闭</button></footer>
 </section>;
}
