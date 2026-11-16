import React, {useEffect, useMemo, useRef, useState} from 'react';
import {useFloatingWindow} from './useFloatingWindow.tsx';
import {applySelectionMethod, clausesToSql, queryAttributeIndices, queryFields, queryOperators, selectionMethods, uniqueQueryValues} from './attributeQuery.mjs';
import panelCss from './attribute-selection.css';

type Clause = {id:number;field:string;operator:string;type:string;value:string;upper:string};
type Props = {project:any;contents:any;activeLayerId:string|null;selection:any[];editing:boolean;onApply:(layerId:string,indices:number[])=>void;onClose:()=>void;onTable:(layerId:string)=>void};
const emptyClause = (id:number):Clause => ({id,field:'',operator:'eq',type:'text',value:'',upper:''});

export function AttributeSelectionPanel(props:Props) {
  const [layerId,setLayerId]=useState(props.activeLayerId||'');
  const layers=props.project.layers.filter((layer:any)=>props.contents[layer.id]?.kind==='vector'&&props.contents[layer.id]?.geojson?.type==='FeatureCollection'&&layer.visible);
  const layer=layers.find((item:any)=>item.id===layerId)||layers[0];
  return <AttributeSelectionForm key={props.project.id+':'+(layer?.id||'')+':'+(layer?.resource.version||'')} {...props} layer={layer} layers={layers} onLayer={setLayerId}/>;
}
function AttributeSelectionForm({project,contents,selection,editing,onApply,onClose,onTable,layer,layers,onLayer}:Props&{layer:any;layers:any[];onLayer:(id:string)=>void}) {
  const element=useRef<HTMLElement>(null),header=useFloatingWindow(element),nextId=useRef(1);
  const collection=contents[layer?.id]?.geojson;
  const fields=useMemo(()=>queryFields(collection),[collection]);
  const [clauses,setClauses]=useState<Clause[]>([emptyClause(0)]),[logic,setLogic]=useState('and'),[mode,setMode]=useState<'builder'|'sql'>('builder'),[sql,setSql]=useState(''),[method,setMethod]=useState('new'),[invert,setInvert]=useState(false),[valuesFor,setValuesFor]=useState<number|null>(null),[message,setMessage]=useState('');
  const usesExpression=method!=='switch'&&method!=='clear';
  const expression=useMemo(()=>{try{return {sql:mode==='sql'?sql:clausesToSql(clauses,logic,fields),error:''};}catch(error:any){return {sql:'',error:error.message};}},[mode,sql,clauses,logic,fields]);
  const query=useMemo(()=>{if(!usesExpression)return {indices:[],error:''};try{if(expression.error)throw new Error(expression.error);return {indices:queryAttributeIndices(collection,expression.sql,{invert}),error:''};}catch(error:any){return {indices:[],error:error.message};}},[usesExpression,collection,expression,invert]);
  const current:number[]=selection.filter(hit=>hit.layerId===layer?.id).map(hit=>hit.index);
  const next=applySelectionMethod(current,query.indices,collection?.features.length||0,method);
  const blocked=editing||!layer||!!query.error;
  useEffect(()=>setMessage(''),[expression.sql,expression.error,method,invert]);
  function patch(id:number,values:Partial<Clause>){setClauses(old=>old.map(clause=>clause.id===id?{...clause,...values}:clause));}
  function apply(close=false){if(blocked)return;onApply(layer.id,next);setMessage('已应用：当前图层选中 '+next.length+' 个要素');if(close)onClose();}
  function switchMode(){if(mode==='builder'){setSql(expression.sql);setMode('sql');}else setMode('builder');}
  return <section ref={element} role="dialog" aria-label="按属性选取" className="gs-tool gs-attribute-selection" style={{right:16,top:100,width:460,height:570}} onKeyDown={event=>{if(event.key==='Escape'){event.stopPropagation();onClose();}}}>
    <style>{panelCss}</style>
    <header {...header}><span>按属性选取</span><button aria-label="关闭按属性选取" onClick={onClose}>×</button></header>
    <div className="gs-tool-fields">
      <label>输入图层<select aria-label="属性选取输入图层" value={layer?.id||''} onChange={event=>onLayer(event.target.value)}>{!layers.length&&<option value="">没有可用的矢量图层</option>}{layers.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      <p className="gs-muted">对已加载并显示的矢量图层选取，地图与属性表同步。</p>
      <label>选择方式<select aria-label="属性选取方式" value={method} onChange={event=>setMethod(event.target.value)}>{selectionMethods.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
      <fieldset disabled={!usesExpression||!layer}>
        <legend>表达式</legend>
        <div className="gs-query-mode"><button aria-pressed={mode==='sql'} onClick={switchMode}>{mode==='builder'?'SQL 输入':'返回条件构建'}</button><span>{mode==='builder'?'通过字段和值构建条件':'支持 AND / OR / NOT 与括号分组'}</span></div>
        {mode==='builder'?<>
          <label>条件关系<select aria-label="条件关系" value={logic} onChange={event=>setLogic(event.target.value)}><option value="and">满足所有条件（AND）</option><option value="or">满足任一条件（OR）</option></select></label>
          {clauses.map((clause,index)=>{
            const field=fields.find(item=>item.key===clause.field),nullary=['is_null','not_null'].includes(clause.operator),list=['in','not_in'].includes(clause.operator),values=field&&valuesFor===clause.id?uniqueQueryValues(collection,field.ref):null;
            return <div className="gs-query-clause" key={clause.id} role="group" aria-label={'条件 '+(index+1)}>
              <div className="gs-query-clause-title"><strong>{index===0?'WHERE':logic.toUpperCase()} · 条件 {index+1}</strong><button aria-label={'删除条件 '+(index+1)} disabled={clauses.length===1} onClick={()=>setClauses(old=>old.filter(item=>item.id!==clause.id))}>删除</button></div>
              <label>字段<select aria-label={'条件 '+(index+1)+' 字段'} value={clause.field} onChange={event=>{const found=fields.find(item=>item.key===event.target.value);patch(clause.id,{field:event.target.value,type:found?.type||'text',operator:'eq',value:found?.type==='boolean'?'true':'',upper:''});setValuesFor(null);}}><option value="">选择字段…</option>{fields.map(item=><option key={item.key} value={item.key}>{item.label}</option>)}</select></label>
              <label>运算符<select aria-label={'条件 '+(index+1)+' 运算符'} value={clause.operator} onChange={event=>patch(clause.id,{operator:event.target.value})}>{queryOperators.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
              {!nullary&&<>
                {!list&&<label>值类型<select aria-label={'条件 '+(index+1)+' 值类型'} value={clause.type} onChange={event=>patch(clause.id,{type:event.target.value,value:event.target.value==='boolean'?'true':'',upper:''})}><option value="text">文本</option><option value="number">数值</option><option value="boolean">布尔值</option></select></label>}
                <label>{list?'值列表（JSON 数组）':clause.operator==='between'?'下界（含）':'比较值'}{!list&&clause.type==='boolean'?<select aria-label={'条件 '+(index+1)+' 比较值'} value={clause.value} onChange={event=>patch(clause.id,{value:event.target.value})}><option value="true">true</option><option value="false">false</option></select>:<input aria-label={'条件 '+(index+1)+' 比较值'} value={clause.value} placeholder={list?'["住宅区", "公园"]':clause.type==='number'?'例如 100':''} onChange={event=>patch(clause.id,{value:event.target.value})}/>}</label>
                {clause.operator==='between'&&<label>上界（含）<input aria-label={'条件 '+(index+1)+' 上界'} value={clause.upper} onChange={event=>patch(clause.id,{upper:event.target.value})}/></label>}
                <button disabled={!field} onClick={()=>setValuesFor(valuesFor===clause.id?null:clause.id)}>获取唯一值</button>
                {values&&<label className="gs-query-values">唯一值（{values.total} 项{values.total>200?'，显示前 200 项':''}）<select aria-label={'条件 '+(index+1)+' 唯一值'} value="" onChange={event=>{if(!event.target.value)return;const value=JSON.parse(event.target.value);if(list){let previous:any[]=[];try{const parsed=JSON.parse(clause.value);if(Array.isArray(parsed))previous=parsed;}catch{}patch(clause.id,{value:JSON.stringify([...new Map([...previous,value].map(item=>[JSON.stringify(item),item])).values()])});}else if(value===null)patch(clause.id,{operator:'is_null'});else patch(clause.id,{type:typeof value==='number'?'number':typeof value==='boolean'?'boolean':'text',value:String(value)});}}><option value="">选择值以填入…</option>{values.values.map(value=><option key={JSON.stringify(value)} value={JSON.stringify(value)}>{value===null?'NULL（空值）':JSON.stringify(value)}</option>)}</select></label>}
              </>}
            </div>;
          })}
          <button disabled={clauses.length>=32} onClick={()=>setClauses(old=>[...old,emptyClause(nextId.current++)])}>添加条件</button>
          <label>表达式预览<textarea aria-label="属性选择表达式预览" rows={3} readOnly value={expression.sql}/></label>
        </>:<>
          <label>SQL 表达式<textarea aria-label="属性选择 SQL" rows={7} spellCheck={false} value={sql} onChange={event=>setSql(event.target.value)} placeholder={'"score" >= 10 AND "name" LIKE \'公园%\''}/></label>
          <p className="gs-muted">支持比较符、IN、BETWEEN、LIKE、IS NULL。文本用单引号，字段用双引号；要素 ID 使用 @id。返回条件构建会恢复原有条件。</p>
        </>}
        <label className="gs-query-check"><input type="checkbox" checked={invert} onChange={event=>setInvert(event.target.checked)}/>反转表达式结果</label>
        <p className="gs-muted">文本区分大小写，数值与文本分别比较；空值使用 IS NULL。</p>
      </fieldset>
      {!usesExpression&&<p>此方式忽略表达式，仅作用于当前输入图层。</p>}
      {query.error&&usesExpression&&<p role="alert" className="gs-query-error">{query.error}</p>}
      {message&&<p role="status">{message}</p>}
      {editing&&<p role="alert">编辑期间锁定选择。保存或取消编辑后可应用。</p>}
    </div>
    <div role="status" className="gs-query-result">{layer?<>当前图层 {collection.features.length} 个要素 · 已选 {current.length}<br/>{query.error?'请完成有效条件':`${usesExpression?'匹配 '+query.indices.length+' 个要素 · ':''}应用后选中 ${next.length} 个要素`}</>:'请先添加或显示矢量图层。'}</div>
    <footer><button disabled={blocked||!usesExpression} onClick={()=>setMessage('表达式有效，匹配 '+query.indices.length+' 个要素')}>验证表达式</button><button disabled={!layer} onClick={()=>onTable(layer.id)}>属性表</button><button disabled={blocked} onClick={()=>apply()}>应用</button><button className="gs-primary" disabled={blocked} onClick={()=>apply(true)}>确定</button></footer>
  </section>;
}
