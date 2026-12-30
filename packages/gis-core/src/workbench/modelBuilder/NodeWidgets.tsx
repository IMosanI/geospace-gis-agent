import React,{useEffect,useRef,useState} from 'react';
import {parseScalar,parseNumberList} from '../toolForm.mjs';
import {
  DATA_KIND_LABELS,
  OPTION_LABELS,
  PARAM_TYPE_LABELS,
  defaultParamValue,
  inputPorts,
  partitionToolFields,
  portDisplayLabel,
} from './referencePorts.mjs';
import {modelBrowserEngine} from './graph.mjs';

const stopPointer=(event:React.SyntheticEvent)=>{event.stopPropagation();};

function formatParamValue(value:any){
  if(value===undefined||value===null)return '未设置';
  if(typeof value==='boolean')return value?'是':'否';
  if(typeof value==='string')return value.length>18?value.slice(0,18)+'…':value||'""';
  return String(value);
}

function layerSummary(content:any){
  if(!content)return '等待加载图层元数据';
  if(content.kind==='vector'){
    const count=content.descriptor?.feature_count??content.geojson?.features?.length;
    const geoms=content.descriptor?.geometry_types?.slice(0,2).join('/');
    return ['矢量',count!=null?`${count} 要素`:null,geoms||null].filter(Boolean).join(' · ');
  }
  if(content.kind==='raster'){
    const bands=content.descriptor?.count;
    const crs=content.descriptor?.crs;
    return ['栅格',bands?`${bands} 波段`:null,crs||null].filter(Boolean).join(' · ');
  }
  return '暂不支持作为模型输入';
}

function InlineNumberList({label,value,resolved,onChange}:any){
  const serialized=JSON.stringify(value??null);
  const [draft,setDraft]=useState(Array.isArray(value)?value.join(', '):'');
  const [error,setError]=useState('');
  const emitted=useRef(serialized);
  useEffect(()=>{
    if(emitted.current!==serialized){
      setDraft(Array.isArray(value)?value.join(', '):'');
      setError('');
      emitted.current=serialized;
    }
  },[serialized]);
  return <div className="gs-model-inline-stack">
    <input
      aria-label={label}
      className="gs-model-inline-input"
      value={draft}
      placeholder="逗号分隔数值"
      onPointerDown={stopPointer}
      onChange={e=>{
        setDraft(e.target.value);
        const result=parseNumberList(e.target.value,{maxItems:resolved?.maxItems??1000,integer:resolved?.items?.type==='integer'});
        setError(result.error||'');
        emitted.current=JSON.stringify(result.value??null);
        onChange(result.value);
      }}
    />
    {error&&<small className="gs-model-inline-error" role="alert">{error}</small>}
  </div>;
}

export function InputNodeBody({node,nodeLabel,layers,contents,onChangeNode}:any){
  const content=node.layer_id?contents[node.layer_id]:null;
  const available=layers.filter((l:any)=>['vector','raster'].includes(contents[l.id]?.kind));
  return <div className="gs-model-node-body" onPointerDown={stopPointer}>
    <div className="gs-model-widget-row">
      <span className="gs-model-widget-key">工程图层</span>
      <select
        aria-label={'输入图层 '+nodeLabel}
        className="gs-model-inline-select"
        value={node.layer_id||''}
        onChange={e=>{
          const nextId=e.target.value||null;
          const prevLayer=layers.find((l:any)=>l.id===node.layer_id);
          const nextLayer=layers.find((l:any)=>l.id===nextId);
          const syncLabel=!node.label||node.label==='输入图层'||(prevLayer&&node.label===prevLayer.name);
          onChangeNode({...node,layer_id:nextId,...(syncLabel&&nextLayer?{label:nextLayer.name}:{})});
        }}
      >
        <option value="">选择本工程图层…</option>
        {available.map((layer:any)=><option key={layer.id} value={layer.id}>{layer.name} ({contents[layer.id]?.kind==='raster'?'栅格':'矢量'})</option>)}
      </select>
    </div>
    <div className="gs-model-node-meta" data-kind={content?.kind||'unknown'}>
      {node.layer_id?layerSummary(content):'未绑定图层 · 可直接下拉选择或从左侧拖入'}
    </div>
  </div>;
}

export function ParamNodeBody({node,nodeLabel,edges,onChangeNode}:any){
  const consumers=edges.filter((e:any)=>e.source===node.id).length;
  const vt=node.value_type||'number';
  function switchType(nextType:string){
    let nextValue:any=defaultParamValue(nextType);
    if(nextType==='number'&&typeof node.value==='number'&&Number.isFinite(node.value))nextValue=node.value;
    else if(nextType==='integer'&&typeof node.value==='number'&&Number.isFinite(node.value))nextValue=Math.round(node.value);
    else if(nextType==='string'&&node.value!==null&&node.value!==undefined)nextValue=String(node.value);
    else if(nextType==='boolean')nextValue=Boolean(node.value);
    onChangeNode({...node,value_type:nextType,value:nextValue});
  }
  return <div className="gs-model-node-body" onPointerDown={stopPointer}>
    <div className="gs-model-widget-row">
      <span className="gs-model-widget-key">类型</span>
      <select
        aria-label={'共享参数类型 '+nodeLabel}
        className="gs-model-inline-select"
        value={vt}
        onChange={e=>switchType(e.target.value)}
      >
        <option value="number">数值 (number)</option>
        <option value="integer">整数 (integer)</option>
        <option value="string">文本 (string)</option>
        <option value="boolean">布尔 (boolean)</option>
      </select>
    </div>
    <div className="gs-model-widget-row">
      <span className="gs-model-widget-key">参数值</span>
      {vt==='boolean'
        ?<label className="gs-model-inline-toggle">
          <input
            aria-label={'共享参数值 '+nodeLabel}
            type="checkbox"
            checked={Boolean(node.value)}
            onChange={e=>onChangeNode({...node,value:e.target.checked})}
          />
          <span>{node.value?'是 (true)':'否 (false)'}</span>
        </label>
        :<input
          aria-label={'共享参数值 '+nodeLabel}
          className="gs-model-inline-input"
          type={vt==='string'?'text':'number'}
          step={vt==='integer'?1:'any'}
          value={node.value??''}
          placeholder={vt==='string'?'输入文本…':'输入数值…'}
          onChange={e=>{
            const raw=e.target.value;
            if(vt==='string')onChangeNode({...node,value:raw},{coalesce:'param:'+node.id});
            else onChangeNode({...node,value:raw===''?null:parseScalar(raw,vt)},{coalesce:'param:'+node.id});
          }}
        />}
    </div>
    <div className="gs-model-node-meta">
      {consumers>0?`已连接到 ${consumers} 个工具参数`:'拖出右侧端口可一对多连接到多个工具参数'}
    </div>
  </div>;
}

export function OutputNodeBody({node,nodeLabel,upstreamNode,upstreamKind,outputResult,renderInputPort,onChangeNode,onDisconnect,onShowResult,onDownloadArtifact}:any){
  return <div className="gs-model-node-body" onPointerDown={stopPointer}>
    <div className="gs-model-port-row gs-model-port-row-data">
      {renderInputPort({name:'source',kind:'any',role:'data',title:'成果输入；点击或拖入上游输出端口'})}
      <span className="gs-model-port-name">输入成果</span>
      {upstreamNode
        ?<span className="gs-model-wire-chip">
          <span>← {upstreamNode.label||upstreamNode.tool_id||upstreamNode.id}</span>
          <button type="button" className="gs-model-mini-btn" aria-label={'断开 '+nodeLabel+' 输入'} onClick={()=>onDisconnect(node.id,'source')}>×</button>
        </span>
        :<span className="gs-model-port-placeholder">待连接上游节点</span>}
    </div>
    <div className="gs-model-widget-row">
      <span className="gs-model-widget-key">成果名</span>
      <input
        aria-label={'成果名称 '+nodeLabel}
        className="gs-model-inline-input"
        value={node.label||''}
        maxLength={200}
        placeholder="命名最终成果…"
        onChange={e=>onChangeNode({...node,label:e.target.value},{coalesce:'label:'+node.id})}
      />
    </div>
    <div className="gs-model-node-meta">
      {upstreamKind==='document'
        ?'运行后保存为可下载文档成果'
        :upstreamKind
          ?`运行后自动加入地图 · ${DATA_KIND_LABELS[upstreamKind]||upstreamKind}`
          :'连接工具成果以发布到地图或下载'}
    </div>
    {outputResult&&<div className="gs-model-output-inline-actions">
      <span className="gs-model-output-ok">✓ {outputResult.layer_id?'已加入地图':'文件成果'}</span>
      {outputResult.layer_id&&onShowResult&&<button type="button" className="gs-model-inline-action" onClick={()=>onShowResult(outputResult.layer_id)}>查看结果</button>}
      {outputResult.artifact_id&&onDownloadArtifact&&<button type="button" className="gs-model-inline-action" onClick={()=>onDownloadArtifact(outputResult)}>下载</button>}
    </div>}
  </div>;
}

export function ToolNodeBody({
  node,
  nodeLabel,
  tool,
  graph,
  layers,
  contents,
  cloudScenes,
  issues,
  byId,
  renderInputPort,
  onChangeNode,
  onDisconnect,
  onSpawnInputForPort,
  onExtractParam,
  onOpenInspector,
  onKeep,
}:any){
  const dataPorts=tool?.id==='qgis.run'?inputPorts(tool,node):tool?.ports||[];
  const {referenceLists,inlineFields,overflowFields}=partitionToolFields(tool,node,graph.edges);
  const nodeIssues=issues.filter((issue:any)=>issue.node_id===node.id);
  const hasOutgoing=graph.edges.some((edge:any)=>edge.source===node.id);
  const browserEngine=modelBrowserEngine(tool);

  function setParam(key:string,value:any,coalesce?:string){
    const next={...(node.parameters||{})};
    if(tool?.id==='qgis.run'&&key.includes(':')){
      const [slot,index]=key.split(':');
      next[slot]=next[slot].map((r:any,i:number)=>i===Number(index)?value||{}:r);
    }else if(value===undefined)delete next[key];
    else next[key]=value;
    onChangeNode({...node,parameters:next},coalesce?{coalesce}:undefined);
  }

  function updateRefList(slot:string,rows:any[]){
    const parameters={...(node.parameters||{}),[slot]:rows};
    if(tool?.id==='raster.calculator'&&slot==='rasters'&&rows.length){
      delete parameters.source;
      onDisconnect(node.id,'source');
    }
    onChangeNode({...node,parameters});
  }

  const engineLabel=node.implementation_id&&node.implementation_id!=='python'
    ?(node.implementation_id==='qgis'?(node.tool_id==='qgis.run'?'QGIS · '+(node.parameters.output_parameter||'OUTPUT'):'QGIS'):node.implementation_id==='arcpy'?'ArcPy':node.implementation_id==='earthengine'?'GEE 云端':'浏览器执行')
    :(browserEngine?'支持浏览器':null);

  if(!tool){
    return <div className="gs-model-node-body" onPointerDown={stopPointer}>
      <div className="gs-model-node-error" role="alert">未找到工具协议：{node.tool_id}</div>
    </div>;
  }

  return <div className="gs-model-node-body" onPointerDown={stopPointer}>
    {dataPorts.map((port:any)=>{
      const edge=graph.edges.find((e:any)=>e.target===node.id&&e.target_port===port.name);
      const upstream=edge?byId.get(edge.source):null;
      const [slot,index]=port.name.split(':');
      const fixed=index===undefined?node.parameters?.[slot]:node.parameters?.[slot]?.[Number(index)];
      const fixedLayer=layers.find((l:any)=>l.resource.id===fixed?.id&&l.resource.kind===fixed?.kind);
      const pLabel=portDisplayLabel(tool,port);
      if(port.kind==='cloud'){
        return <div key={port.name} className="gs-model-port-row gs-model-port-row-data">
          {renderInputPort({name:port.name,kind:'cloud',role:'data',disabled:true,title:'固定云端场景；可直接下拉选择'})}
          <span className="gs-model-port-name">{pLabel}{port.required?' *':''}</span>
          <select
            aria-label={'节点云端场景 '+nodeLabel}
            className="gs-model-inline-select"
            value={fixed?.id||''}
            onChange={e=>{
              const scene=(cloudScenes||[]).find((s:any)=>s.id===e.target.value);
              setParam(port.name,scene?.reference);
            }}
          >
            <option value="">选择检索的场景…</option>
            {(cloudScenes||[]).map((s:any)=><option key={s.id} value={s.id}>{s.scene_id} · 云量{s.scene_cloud_percent}%</option>)}
          </select>
        </div>;
      }
      return <div key={port.name} className="gs-model-port-row gs-model-port-row-data">
        {renderInputPort({name:port.name,kind:port.kind,role:'data',title:(DATA_KIND_LABELS[port.kind]||port.kind)+'输入；点击或拖入输出端口'})}
        <span className="gs-model-port-name" title={pLabel}>{pLabel}{port.required?' *':''}</span>
        {upstream
          ?<span className="gs-model-wire-chip" data-kind={port.kind}>
            <span>← {upstream.label||upstream.tool_id||upstream.id}</span>
            <button type="button" className="gs-model-mini-btn" aria-label={'断开 '+nodeLabel+' '+port.name} onClick={()=>onDisconnect(node.id,port.name)}>×</button>
          </span>
          :<div className="gs-model-port-control">
            <select
              aria-label={nodeLabel+' '+pLabel}
              className="gs-model-inline-select"
              value={fixedLayer?.id||''}
              onChange={e=>{
                const layer=layers.find((l:any)=>l.id===e.target.value);
                setParam(port.name,layer?{kind:layer.resource.kind,id:layer.resource.id,version:layer.resource.version}:undefined);
              }}
            >
              <option value="">连线或选图层…</option>
              {layers.filter((l:any)=>contents[l.id]?.kind===port.kind).map((l:any)=><option key={l.id} value={l.id}>{l.name}</option>)}
            </select>
            <button
              type="button"
              className="gs-model-mini-btn"
              title="在左侧创建输入图层节点并连线"
              aria-label={'为 '+nodeLabel+' '+port.name+' 添加输入节点'}
              onClick={()=>onSpawnInputForPort(node.id,port)}
            >＋</button>
          </div>}
      </div>;
    })}

    {referenceLists.map((listField:any)=>{
      const slot=listField.key;
      const rows=Array.isArray(node.parameters?.[slot])?node.parameters[slot]:[];
      const kind=tool.reference_list_types?.[slot]||(slot==='rasters'?'raster':'vector');
      const named=['raster.calculator','raster.weighted_mean'].includes(tool.id);
      const weighted=tool.id==='raster.weighted_mean';
      return <div key={slot} className="gs-model-reflist-section">
        <div className="gs-model-reflist-head">
          <span>{listField.label} ({rows.length})</span>
          <button
            type="button"
            className="gs-model-inline-action"
            disabled={rows.length>=8}
            onClick={()=>updateRefList(slot,[...rows,named?{alias:'R'+(rows.length+1),band:1,...(weighted?{weight:1}:{})}:{}])}
          >＋ 输入</button>
        </div>
        {rows.map((row:any,index:number)=>{
          const path=slot+':'+index;
          const edge=graph.edges.find((e:any)=>e.target===node.id&&e.target_port===path);
          const upstream=edge?byId.get(edge.source):null;
          const fixedLayer=layers.find((l:any)=>l.resource.kind===row?.kind&&l.resource.id===row?.id);
          return <div key={path} className="gs-model-reflist-row">
            <div className="gs-model-port-row gs-model-port-row-data">
              {renderInputPort({name:path,kind,role:'data',title:`多输入 ${index+1}（${DATA_KIND_LABELS[kind]||kind}）`})}
              <span className="gs-model-port-name">{row?.alias||`${index+1}`}</span>
              {upstream
                ?<span className="gs-model-wire-chip" data-kind={kind}>
                  <span>← {upstream.label||upstream.tool_id}</span>
                  <button type="button" className="gs-model-mini-btn" aria-label={'断开 '+nodeLabel+' '+path} onClick={()=>onDisconnect(node.id,path)}>×</button>
                </span>
                :<select
                  aria-label={`${nodeLabel} ${slot} ${index+1}`}
                  className="gs-model-inline-select"
                  value={fixedLayer?.id||''}
                  onChange={e=>{
                    const selected=layers.find((l:any)=>l.id===e.target.value);
                    const meta={...row};
                    for(const k of ['id','kind','version'])delete meta[k];
                    updateRefList(slot,rows.map((r:any,i:number)=>i===index?{...meta,...selected?.resource}:r));
                  }}
                >
                  <option value="">连线或选图层…</option>
                  {layers.filter((l:any)=>contents[l.id]?.kind===kind).map((l:any)=><option key={l.id} value={l.id}>{l.name}</option>)}
                </select>}
              {index===rows.length-1&&<button
                type="button"
                className="gs-model-mini-btn"
                title="移除末项"
                aria-label={`移除 ${nodeLabel} ${path}`}
                onClick={()=>{onDisconnect(node.id,path);updateRefList(slot,rows.slice(0,-1));}}
              >×</button>}
            </div>
            {named&&<div className="gs-model-reflist-meta">
              <input
                aria-label={`${nodeLabel} 变量名 ${index+1}`}
                className="gs-model-inline-input"
                value={row?.alias||''}
                placeholder="变量"
                onChange={e=>updateRefList(slot,rows.map((r:any,i:number)=>i===index?{...r,alias:e.target.value}:r))}
              />
              <input
                aria-label={`${nodeLabel} 波段 ${index+1}`}
                className="gs-model-inline-input gs-model-mini-num"
                type="number"
                min={1}
                max={16}
                value={row?.band??1}
                title="波段"
                onChange={e=>updateRefList(slot,rows.map((r:any,i:number)=>i===index?{...r,band:Number(e.target.value)}:r))}
              />
              {weighted&&<input
                aria-label={`${nodeLabel} 权重 ${index+1}`}
                className="gs-model-inline-input gs-model-mini-num"
                type="number"
                min={0}
                step="any"
                value={row?.weight??1}
                title="权重"
                onChange={e=>updateRefList(slot,rows.map((r:any,i:number)=>i===index?{...r,weight:Number(e.target.value)}:r))}
              />}
            </div>}
          </div>;
        })}
      </div>;
    })}

    {inlineFields.length>0&&<div className="gs-model-params-section">
      {inlineFields.map((field:any)=>{
        const edge=graph.edges.find((e:any)=>e.target===node.id&&e.target_port===field.key);
        const paramSource=edge?byId.get(edge.source):null;
        const value=node.parameters?.[field.key];
        const aria=`${nodeLabel} ${field.label}`;
        const canWire=Boolean(field.paramKind);
        return <div key={field.key} className={'gs-model-port-row gs-model-port-row-param'+(field.widgetKind==='expression'?' multiline':'')}>
          {canWire&&renderInputPort({
            name:field.key,
            kind:field.paramKind,
            role:'param',
            title:`标量参数端口（${PARAM_TYPE_LABELS[field.paramKind]||field.paramKind}）；可从共享参数节点连入`,
          })}
          <span className="gs-model-widget-key" title={field.resolved?.description||field.label}>
            {field.label}{field.required?' *':''}
          </span>
          {paramSource
            ?<span className="gs-model-wire-chip gs-model-param-chip" data-kind={paramSource.value_type||'number'}>
              <span>← {paramSource.label||'参数'}: {formatParamValue(paramSource.value)}</span>
              <button
                type="button"
                className="gs-model-mini-btn"
                title="断开共享参数并恢复为固定值"
                aria-label={'断开参数 '+nodeLabel+' '+field.key}
                onClick={()=>{
                  onDisconnect(node.id,field.key);
                  if(paramSource.value!==null&&paramSource.value!==undefined)setParam(field.key,paramSource.value);
                }}
              >×</button>
            </span>
            :<div className="gs-model-param-control">
              {field.widgetKind==='enum'
                ?<select
                  aria-label={aria}
                  className="gs-model-inline-select"
                  value={value??''}
                  onChange={e=>setParam(field.key,e.target.value===''?undefined:field.resolved.type==='number'||field.resolved.type==='integer'?Number(e.target.value):e.target.value)}
                >
                  <option value="">请选择…</option>
                  {(field.resolved.enum||[field.resolved.const]).map((option:any)=><option key={String(option)} value={option}>{OPTION_LABELS[String(option)]||String(option)}</option>)}
                </select>
                :field.widgetKind==='boolean'
                  ?<label className="gs-model-inline-toggle">
                    <input
                      aria-label={aria}
                      type="checkbox"
                      checked={value??field.resolved.default??false}
                      onChange={e=>setParam(field.key,e.target.checked)}
                    />
                    <span>{(value??field.resolved.default??false)?'开':'关'}</span>
                  </label>
                  :field.widgetKind==='expression'
                    ?<textarea
                      aria-label={aria}
                      className="gs-model-inline-textarea"
                      rows={2}
                      spellCheck={false}
                      value={value??''}
                      placeholder="例如 (B2-B1)/(B2+B1)"
                      onChange={e=>setParam(field.key,e.target.value||undefined,'param:'+node.id+':'+field.key)}
                    />
                    :field.widgetKind==='number_list'
                      ?<InlineNumberList label={aria} value={value} resolved={field.resolved} onChange={(v:any)=>setParam(field.key,v,'param:'+node.id+':'+field.key)}/>
                      :field.widgetKind==='query_value'
                        ?<div className="gs-model-query-inline">
                          <select
                            aria-label={aria+' 类型'}
                            className="gs-model-inline-select gs-model-mini-type"
                            value={value===null?'null':typeof value==='undefined'?'string':typeof value}
                            onChange={e=>setParam(field.key,e.target.value==='number'?0:e.target.value==='boolean'?false:e.target.value==='null'?null:'')}
                          >
                            <option value="string">字</option>
                            <option value="number">数</option>
                            <option value="boolean">布</option>
                            <option value="null">空</option>
                          </select>
                          {value===null
                            ?<span className="gs-model-port-placeholder">null</span>
                            :typeof value==='boolean'
                              ?<select aria-label={aria} className="gs-model-inline-select" value={String(value)} onChange={e=>setParam(field.key,e.target.value==='true')}><option value="true">是</option><option value="false">否</option></select>
                              :<input aria-label={aria} className="gs-model-inline-input" type={typeof value==='number'?'number':'text'} value={value??''} onChange={e=>setParam(field.key,typeof value==='number'?parseScalar(e.target.value,'number'):e.target.value,'param:'+node.id+':'+field.key)}/>}
                        </div>
                        :<input
                          aria-label={aria}
                          className="gs-model-inline-input"
                          type={field.widgetKind==='string'?'text':'number'}
                          step={field.widgetKind==='integer'?1:'any'}
                          min={field.resolved.minimum}
                          max={field.resolved.maximum}
                          value={value??''}
                          placeholder={field.resolved.default===undefined?'':String(field.resolved.default)}
                          onChange={e=>setParam(field.key,e.target.value===''?undefined:parseScalar(e.target.value,field.widgetKind),'param:'+node.id+':'+field.key)}
                        />}
              {canWire&&<button
                type="button"
                className="gs-model-extract-btn"
                title={'提取「'+field.label+'」为共享参数节点'}
                aria-label={'提取共享参数 '+nodeLabel+' '+field.key}
                onClick={()=>onExtractParam(node.id,field)}
              >↗</button>}
            </div>}
        </div>;
      })}
    </div>}

    {(engineLabel||overflowFields.length>0||(!hasOutgoing&&tool.output_type!=='document'))&&<div className="gs-model-node-footer">
      {engineLabel&&<button type="button" className="gs-model-engine-pill" onClick={()=>onOpenInspector(node.id)} title="点击在属性面板切换执行位置">{engineLabel}</button>}
      {overflowFields.length>0&&<button type="button" className="gs-model-more-btn" onClick={()=>onOpenInspector(node.id)}>更多参数 ({overflowFields.length}) ▸</button>}
      {!hasOutgoing&&tool.output_type!=='document'&&<button type="button" className="gs-model-inline-action gs-model-keep-btn" onClick={()=>onKeep(node.id)}>＋ 保留成果</button>}
    </div>}

    {nodeIssues.length>0&&<div className="gs-model-node-error">
      {nodeIssues[0].message}{nodeIssues.length>1?`（另有 ${nodeIssues.length-1} 项）`:''}
    </div>}
  </div>;
}
