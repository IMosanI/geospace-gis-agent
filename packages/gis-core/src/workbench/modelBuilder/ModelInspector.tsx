import {outputKind} from './processing.mjs';
import {ProcessingEditor} from './Processing';
import {ReferenceListField} from './ReferenceListField';
import React,{useEffect,useRef,useState} from 'react';
import {resolveInput,parseScalar,parseNumberList} from '../toolForm.mjs';
import {modelBrowserEngine} from './graph.mjs';
import {RasterGridFields} from '../RasterGridFields';
import {gridDefaults} from '../rasterGridForm.mjs';
import {FIELD_LABELS,OPTION_LABELS,PARAM_TYPE_LABELS,defaultParamValue,paramKindForField,paramTypeCompatible} from './referencePorts.mjs';

const json=(value:any)=>JSON.stringify(value,null,2);

function JsonField({label,value,onChange}:any){
  const [draft,setDraft]=useState(value===undefined?'':json(value)),[error,setError]=useState('');
  useEffect(()=>{setDraft(value===undefined?'':json(value));setError('');},[json(value)]);
  return <label>{label}<textarea rows={3} value={draft} onChange={e=>{setDraft(e.target.value);try{onChange(e.target.value.trim()?JSON.parse(e.target.value):undefined);setError('');}catch{setError('请输入有效 JSON，例如数组 [100, 20, 101, 21]');}}}/>{error&&<small role="alert">{error}</small>}</label>;
}

function NumberListField({label,value,node,onChange}:any){
  const [draft,setDraft]=useState(value?.join(', ')||''),[error,setError]=useState('');
  const emitted=useRef(json(value));
  useEffect(()=>{if(emitted.current!==json(value)){setDraft(value?.join(', ')||'');setError('');emitted.current=json(value);}},[json(value)]);
  return <label>{label}<input value={draft} placeholder="逗号分隔的数值" onChange={e=>{setDraft(e.target.value);const result=parseNumberList(e.target.value,{maxItems:node.maxItems??1000,integer:node.items?.type==='integer'});setError(result.error||'');emitted.current=json(result.value);onChange(result.value);}}/>{error&&<small role="alert">{error}</small>}</label>;
}

export function ModelInspector({node,graph,catalog,project,contents,issues,onChange,onConnect,onDisconnect,onDelete,onKeep,onBranch,onCloseInspector,onSelectNode}:any){
  if(!node)return <div className="gs-model-inspector-empty">
    <div className="gs-model-inspector-head"><h3>高级属性</h3>{onCloseInspector&&<button type="button" className="gs-model-mini-btn" aria-label="关闭属性面板" onClick={onCloseInspector}>×</button>}</div>
    <p>常用参数可直接在画板节点卡片中修改。选择任意节点可在此查看完整参数、目标网格、执行位置与高级 JSON。</p>
    <p>点击“检查”或“保存并运行”时，问题会自动定位到对应节点。</p>
  </div>;

  const tool=catalog.find((t:any)=>t.id===node.tool_id),schema=tool?.input_schema||{},ports=tool?.ports||[];
  const browserEngine=modelBrowserEngine(tool);
  const type=(n:any)=>n.kind==='input'?contents[n.layer_id]?.kind:outputKind(catalog.find((t:any)=>t.id===n.tool_id),n);
  function param(key:string,value:any){const next={...node.parameters};if(value===undefined)delete next[key];else next[key]=value;onChange({...node,parameters:next});}
  const fields=Object.entries(schema.properties||{}).filter(([key])=>!ports.some((p:any)=>p.name===key)&&!(schema.properties.source&&['geometry','coordinate'].includes(key))&&!(key==='dataset_id'&&schema.properties.source));
  const title=node.kind==='tool'?'处理参数':node.kind==='input'?'输入数据':node.kind==='param'?'共享参数':'输出成果';
  const paramNodes=(graph?.nodes||[]).filter((n:any)=>n.kind==='param');

  return <div className="gs-model-inspector-inner">
    <div className="gs-model-inspector-head">
      <h3>{title}</h3>
      {onCloseInspector&&<button type="button" className="gs-model-mini-btn" aria-label="关闭属性面板" onClick={onCloseInspector}>×</button>}
    </div>
    <label>{node.kind==='output'?'成果名称':'节点名称'}<input value={node.label} maxLength={200} onChange={e=>onChange({...node,label:e.target.value})}/></label>

    {node.kind==='input'&&<label>来源图层<select value={node.layer_id||''} onChange={e=>onChange({...node,layer_id:e.target.value||null})}><option value="">选择本工程图层…</option>{project.layers.filter((l:any)=>['vector','raster'].includes(contents[l.id]?.kind)).map((l:any)=><option key={l.id} value={l.id}>{l.name} · {contents[l.id]?.kind==='raster'?'栅格':contents[l.id]?.kind==='vector'?'矢量':'读取中'}</option>)}</select></label>}

    {node.kind==='param'&&<>
      <label>参数类型
        <select aria-label="共享参数类型" value={node.value_type||'number'} onChange={e=>{
          const nextType=e.target.value;
          onChange({...node,value_type:nextType,value:defaultParamValue(nextType)});
        }}>
          <option value="number">数值 (number)</option>
          <option value="integer">整数 (integer)</option>
          <option value="string">文本 (string)</option>
          <option value="boolean">布尔 (boolean)</option>
        </select>
      </label>
      <label>参数值
        {(node.value_type||'number')==='boolean'
          ?<select aria-label="共享参数值" value={String(Boolean(node.value))} onChange={e=>onChange({...node,value:e.target.value==='true'})}><option value="true">是 (true)</option><option value="false">否 (false)</option></select>
          :<input aria-label="共享参数值" type={node.value_type==='string'?'text':'number'} step={node.value_type==='integer'?1:'any'} value={node.value??''} onChange={e=>{
            const raw=e.target.value;
            onChange({...node,value:node.value_type==='string'?raw:(raw===''?null:parseScalar(raw,node.value_type||'number'))});
          }}/>}
      </label>
      <div className="gs-model-param-links">
        <strong>已连接的工具参数</strong>
        {!(graph?.edges||[]).some((e:any)=>e.source===node.id)&&<p>尚未连接到任何工具节点。从右侧端口拖线到工具的标量参数插槽即可一对多复用。</p>}
        {(graph?.edges||[]).filter((e:any)=>e.source===node.id).map((edge:any)=>{
          const target=graph.nodes.find((n:any)=>n.id===edge.target);
          return <div key={edge.id} className="gs-model-param-link-row">
            <button type="button" onClick={()=>onSelectNode?.(edge.target)}>{target?.label||target?.tool_id||edge.target} · {FIELD_LABELS[edge.target_port]||edge.target_port}</button>
            <button type="button" className="gs-model-mini-btn" aria-label={'断开连接 '+edge.target_port} onClick={()=>onDisconnect(edge.target,edge.target_port)}>×</button>
          </div>;
        })}
      </div>
    </>}

    {node.kind==='output'&&<p>连接工具成果到左侧输入端口。空间成果加入地图，统计与制图成果保留为可下载文件。</p>}

    {tool?.id==='qgis.run'&&<ProcessingEditor {...{node,graph,tool,onChange,onConnect,onDisconnect,onKeep,onBranch,contents,catalog,project}}/>}
    {node.kind==="tool"&&tool?.id!=='qgis.run'&&<label>执行位置<select aria-label="执行位置" value={node.implementation_id==="python"?"":node.implementation_id||""} onChange={e=>{const next={...node};if(e.target.value)next.implementation_id=e.target.value;else delete next.implementation_id;onChange(next);}}><option value="">{tool?.id.startsWith('earthengine.')?'GEE 云端（经 GIS 服务）':'GIS 服务'}</option>{tool?.id.startsWith('earthengine.')&&<option value="earthengine">GEE 云端</option>}{tool?.id==='vector.buffer'&&<option value="qgis">QGIS · 米制缓冲</option>}{['vector.buffer','vector.intersection','raster.stats','raster.reproject'].includes(tool?.id)&&<option value="arcpy">ArcGIS Pro · ArcPy（需本机许可）</option>}{browserEngine&&<option value={browserEngine.id}>浏览器 · 工作台执行</option>}</select>{node.implementation_id&&node.implementation_id.startsWith("browser-")&&<small>运行到此节点时需在工作台确认浏览器执行。</small>}</label>}

    {tool&&tool.id!=='qgis.run'&&<>
      <p className="gs-model-description">{tool.description}</p>
      {ports.map((port:any)=>{
        if(port.kind==='cloud'){
          const boundScene=(project.earthengine_scenes||[]).find((s:any)=>s.id===node.parameters?.[port.name]?.id);
          return <label key={port.name}>云端场景 *<select aria-label="模型云端场景" value={node.parameters?.[port.name]?.id||''} onChange={e=>{const scene=project.earthengine_scenes?.find((s:any)=>s.id===e.target.value);param(port.name,scene?.reference);}}><option value="">选择本工程检索到的场景…</option>{(project.earthengine_scenes||[]).map((s:any)=><option key={s.id} value={s.id}>{s.scene_id} · 场景云量{s.scene_cloud_percent}%</option>)}</select><small>固定查询范围、日期和场景版本；云计算完成后输出真实栅格。可先在助手中检索场景。</small>{boundScene&&<small>时间：{boundScene.query.start} — {boundScene.query.end}（结束不含）<br/>WGS84范围：{boundScene.query.bbox.join(', ')}<br/>源网格：{boundScene.projection.crs} · 10米</small>}</label>;
        }
        const edge=graph.edges.find((e:any)=>e.target===node.id&&e.target_port===port.name),fixed=node.parameters?.[port.name];
        const fixedLayer=project.layers.find((l:any)=>l.resource.id===fixed?.id&&l.resource.kind===fixed?.kind);
        return <label key={port.name}>{resolveInput(schema,schema.properties?.[port.name])['x-geospace-label']||FIELD_LABELS[port.name]||schema.properties?.[port.name]?.title||port.name} {port.required?'*':''}<select value={edge?'node:'+edge.source:fixedLayer?'layer:'+fixedLayer.id:''} onChange={e=>{const [kind,id]=e.target.value.split(':');if(kind==='node')onConnect(id,node.id,port.name);else {onDisconnect(node.id,port.name);const layer=project.layers.find((l:any)=>l.id===id);param(port.name,layer?{kind:layer.resource.kind,id:layer.resource.id,version:layer.resource.version}:undefined);}}}><option value="">连接端口或选择图层…</option><optgroup label="上游节点">{graph.nodes.filter((n:any)=>n.id!==node.id&&n.kind!=='output'&&n.kind!=='param'&&type(n)===port.kind).map((n:any)=><option key={n.id} value={'node:'+n.id}>{n.label||n.tool_id}</option>)}</optgroup><optgroup label="工程图层">{project.layers.filter((l:any)=>contents[l.id]?.kind===port.kind).map((l:any)=><option key={l.id} value={'layer:'+l.id}>{l.name}</option>)}</optgroup></select></label>;
      })}

      {fields.map(([key,raw]:any)=>{
        const resolved=resolveInput(schema,raw),value=node.parameters?.[key],label=(resolved['x-geospace-label']||FIELD_LABELS[key]||resolved.title||key)+(schema.required?.includes(key)?' *':'');
        const wiredEdge=graph.edges.find((e:any)=>e.target===node.id&&e.target_port===key);
        const wiredParam=wiredEdge?graph.nodes.find((n:any)=>n.id===wiredEdge.source):null;
        const pKind=paramKindForField(tool,key,resolved);
        const compatibleParams=pKind?paramNodes.filter((pn:any)=>paramTypeCompatible(pn.value_type,pKind)):[];

        if(wiredParam){
          return <div key={key} className="gs-model-inspector-wired">
            <span>{label}</span>
            <div>
              <strong>← 共享参数：{wiredParam.label||'参数'} ({String(wiredParam.value??'未填')})</strong>
              <button type="button" onClick={()=>{onDisconnect(node.id,key);if(wiredParam.value!==null&&wiredParam.value!==undefined)param(key,wiredParam.value);}}>改回固定值</button>
            </div>
          </div>;
        }
        if(tool.reference_lists?.includes(key))return <ReferenceListField key={key} slot={key} {...{node,tool,graph,project,contents,catalog,onChange,onConnect,onDisconnect}}/>;
        if(key==='grid'&&['raster.align','raster.calculator','raster.change_matrix','raster.kernel_density','raster.road_cost','raster.weighted_mean'].includes(tool.id))return <React.Fragment key={key}><label className="gs-model-checkbox"><input type="checkbox" checked={!!value} onChange={e=>param(key,e.target.checked?gridDefaults():undefined)}/>指定目标网格（与参考栅格二选一）</label>{value&&<RasterGridFields value={value} onChange={(grid:any)=>param(key,grid)}/>}</React.Fragment>;

        let control:React.ReactNode;
        if(tool.id==='vector.query'&&key==='value')control=<label>比较值<select aria-label="比较值类型" value={value===null?'null':typeof value==='undefined'?'string':typeof value} onChange={e=>param(key,e.target.value==='number'?0:e.target.value==='boolean'?false:e.target.value==='null'?null:'')}><option value="string">文字</option><option value="number">数值</option><option value="boolean">布尔</option><option value="null">空值</option></select>{value===null?<small>按空值比较</small>:typeof value==='boolean'?<select value={String(value)} onChange={e=>param(key,e.target.value==='true')}><option value="true">是</option><option value="false">否</option></select>:<input type={typeof value==='number'?'number':'text'} value={value??''} onChange={e=>param(key,typeof value==='number'?parseScalar(e.target.value,'number'):e.target.value)}/>}</label>;
        else if(resolved.enum||resolved.const)control=<label>{label}<select value={value??''} onChange={e=>param(key,e.target.value===''?undefined:resolved.type==='number'||resolved.type==='integer'?Number(e.target.value):e.target.value)}><option value="">请选择…</option>{(resolved.enum||[resolved.const]).map((v:any)=><option key={String(v)} value={v}>{OPTION_LABELS[String(v)]||String(v)}</option>)}</select></label>;
        else if(resolved.type==='boolean')control=<label className="gs-model-checkbox"><input type="checkbox" checked={value??resolved.default??false} onChange={e=>param(key,e.target.checked)}/>{label}</label>;
        else if(['distances','breaks','new_values','bands'].includes(key)&&resolved.type==='array'&&['integer','number'].includes(resolved.items?.type))control=<NumberListField key={node.id+key} label={label} value={value} node={resolved} onChange={(v:any)=>param(key,v)}/>;
        else if(key==='expression')control=<label>{label}<textarea spellCheck={false} value={value??''} placeholder="例如 (B2-B1)/(B2+B1)" onChange={e=>param(key,e.target.value||undefined)}/><small>{resolved.description}</small></label>;
        else if(['number','integer','string'].includes(resolved.type))control=<label>{label}<input type={resolved.type==='string'?'text':'number'} step={resolved.type==='integer'?1:'any'} min={resolved.minimum} max={resolved.maximum} value={value??''} placeholder={resolved.default===undefined?'':String(resolved.default)} onChange={e=>param(key,e.target.value===''?undefined:parseScalar(e.target.value,resolved.type))}/>{resolved.description&&<small>{resolved.description}</small>}</label>;
        else control=<JsonField label={label+'（JSON）'} value={value} onChange={(v:any)=>param(key,v)}/>;

        return <React.Fragment key={key}>
          {control}
          {compatibleParams.length>0&&<div className="gs-model-bind-param">
            <select aria-label={'绑定共享参数 '+key} value="" onChange={e=>{if(e.target.value)onConnect(e.target.value,node.id,key);}}>
              <option value="">改用共享参数（{PARAM_TYPE_LABELS[pKind!]||pKind}）…</option>
              {compatibleParams.map((pn:any)=><option key={pn.id} value={pn.id}>{pn.label||'共享参数'} = {String(pn.value??'')}</option>)}
            </select>
          </div>}
        </React.Fragment>;
      })}
      <details><summary>高级参数 JSON</summary><JsonField label="仅限此工具协议中的参数" value={node.parameters||{}} onChange={(v:any)=>{if(v&&typeof v==='object'&&!Array.isArray(v))onChange({...node,parameters:v});}}/></details>
      {tool.output_type!=='document'&&<button onClick={()=>onKeep(node.id)}>＋ 保留这个成果</button>}
    </>}

    {issues.filter((i:any)=>i.node_id===node.id).map((i:any,index:number)=><p key={index} role="alert" className="gs-model-error">{i.message}</p>)}
    <button className="gs-model-delete" onClick={()=>onDelete(node.id)}>删除节点及其连接</button>
  </div>;
}
