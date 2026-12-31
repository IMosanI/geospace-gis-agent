import React,{useRef,useState} from 'react';
import type {Content,Layer} from './api';
import {browseLayers} from './layerBrowser';
import {WorkbenchMenu} from './WorkbenchMenu';

import {PaneActions,type PaneTools} from './PaneActions';
type Props={
  onManage?:(ids:string[])=>void;
  historyTools?:ReturnType<typeof import('./MapHistory').useMapHistory>;
  paneTools?:Omit<PaneTools,'ids'>;
  layers:Layer[];contents:Record<string,Content>;selected:string|null;canRebind:boolean;
  onPalette?:(layer:Layer,palette:'terrain'|'gray')=>void;
  terrainId?:string;onOpacity?:(layer:Layer,opacity:number)=>void;
  styleOpen?:boolean;tableOpen?:boolean;
  onSelect:(id:string)=>void;onChange:(layer:Layer,patch:Partial<Layer>)=>void;
  onBatchVisibility?:(visibility:Record<string,boolean>)=>void;
  onMove:(layer:Layer,index:number)=>void;onLocate:(id:string)=>void;onTable:()=>void;onStyle:()=>void;
  onRebind:(layer:Layer)=>void;onExport:(layer:Layer)=>void;onRemove:(layer:Layer)=>void;
  sourceStatus:(layer:Layer)=>React.ReactNode;
};

function layerSymbol(layer:Layer,content:Content){
  if(layer.resource.kind==='wms')return '◎';
  if(content?.kind==='raster'||layer.resource.kind==='raster')return '▦';
  const types=content?.descriptor?.geometry_types||[];
  if(types.some((type:string)=>type.includes('Polygon')))return '■';
  if(types.some((type:string)=>type.includes('LineString')))return '╱';
  return '●';
}

export function LayerList({onManage,historyTools,paneTools,terrainId,onOpacity,onPalette,layers,contents,selected,canRebind,styleOpen=false,tableOpen=false,onSelect,onChange,onBatchVisibility,onMove,onLocate,onTable,onStyle,onRebind,onExport,onRemove,sourceStatus}:Props){
  const [copied,setCopied]=useState<{id:string;kind:string;style:Layer['style']}>();
  const flags=historyTools?.state?.flags;
  const [multi,setMulti]=useState<string[]>([]);
  const available=new Set(layers.map(l=>l.id));
  const ids=selected&&available.has(selected)?multi.includes(selected)?multi.filter(id=>available.has(id)):[selected]:[];
  const groups=paneTools?.manager.workspace?.groups||[];
  function select(event:React.MouseEvent,layer:Layer){
    const start=ordered.findIndex(l=>l.id===selected);
    const index=ordered.findIndex(l=>l.id===layer.id);
    let next=[layer.id];
    if(event.shiftKey&&start>=0)next=ordered.slice(Math.min(index,start),Math.max(index,start)+1).map(l=>l.id);
    else if(event.ctrlKey||event.metaKey)next=ids.includes(layer.id)?ids.filter(k=>k!==layer.id):[...ids,layer.id];
    setMulti(next);onSelect(next.includes(layer.id)?layer.id:next.at(-1)||'');
  }
  const [search,setSearch]=useState('');
  const [grouped,setGrouped]=useState(false);
  const [rename,setRename]=useState<{id:string;name:string}|null>(null);
  const [menuRequest,setMenuRequest]=useState<{id:string;sequence:number}>();
  const drag=useRef<string|null>(null);
  const [dropTarget,setDropTarget]=useState<string|null>(null);
  const [scope,setScope]=useState('all');
  const [restore,setRestore]=useState<Record<string,boolean>|null>(null);
  const query=search.trim().toLocaleLowerCase();
  const filtering=!!query||scope!=='all';
  function isolate(){
    if(!ids.length)return;
    if(!restore)setRestore(Object.fromEntries(layers.map(l=>[l.id,l.visible])));
    onBatchVisibility?.(Object.fromEntries(layers.map(l=>[l.id,ids.includes(l.id)])));
  }
  function submitName(event:React.FormEvent,layer:Layer){
    event.preventDefault();
    const name=rename?.name.trim();
    if(!name)return;
    setRename(null);
    if(name!==layer.name)onChange(layer,{name});
  }

  function renderLayerRow(layer:Layer,index:number){
    const flag=flags?.[layer.id],locked=!!flag?.locked;
    const command=(args:object)=>historyTools?.run({action:'layer',layer_id:layer.id,...args});
    const content=contents[layer.id],hasTable=!!content&&content.kind!=='wms';
    return <div key={layer.id} className={'gs-layer'+(ids.includes(layer.id)?' selected':'')} data-drop={dropTarget===layer.id}
      onContextMenu={event=>{
        if((event.target as HTMLElement).closest('input,select,textarea'))return;
        event.preventDefault();
        onSelect(layer.id);
        setMenuRequest(previous=>({id:layer.id,sequence:(previous?.sequence||0)+1}));
      }}
      onDragOver={event=>{if(drag.current&&drag.current!==layer.id){event.preventDefault();setDropTarget(layer.id);}}}
      onDrop={event=>{
        if(!drag.current)return;
        event.preventDefault();
        const source=layers.find(value=>value.id===drag.current);
        if(groups.find(g=>g.members.includes(layer.id))!==groups.find(g=>g.members.includes(drag.current!))){
          if(groups.some(g=>g.members.includes(layer.id)))return; // The destination group handles the drop.
          const id=drag.current;
          paneTools?.manager.update(ws=>({...ws,groups:ws.groups.map(g=>({...g,members:g.members.filter(m=>m!==id)}))}));
          drag.current=null;setDropTarget(null);return;
        }
        drag.current=null;setDropTarget(null);
        if(source&&source.id!==layer.id)onMove(source,index);
      }}>
      <div>
        <input aria-label={layer.name+'可见性'} type="checkbox" checked={layer.visible} onChange={event=>onChange(layer,{visible:event.target.checked})}/>
        <button className="gs-layername" title={layer.name} draggable={!filtering&&!grouped} onDragStart={event=>{
          drag.current=layer.id;event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',layer.name);
        }} onDragEnd={()=>{drag.current=null;setDropTarget(null);}} onDoubleClick={()=>content&&onLocate(layer.id)} onClick={e=>select(e,layer)}>{layer.name}</button>
        {(flag?.favorite||locked)&&<span className="gs-layer-tag" title="收藏 / 锁定">{flag?.favorite?'★':''}{locked?'锁':''}</span>}
        {terrainId===layer.id?<span className="gs-layer-tag" title="当前三维地形源">DEM</span>:layer.style.extrusion?.enabled?<span className="gs-layer-tag">3D</span>:null}
        <span className="gs-layer-symbol" style={{color:layer.style.color}} aria-hidden="true">{content?.kind==='raster'&&layer.style.raster?.mode==='single'?'▰':layerSymbol(layer,content)}</span>
      </div>
      {selected===layer.id&&<div className="gs-layer-actions">
        <button disabled={!content} onClick={()=>onLocate(layer.id)}>定位</button>
        <button disabled={locked} aria-pressed={styleOpen} onClick={onStyle}>样式</button>
        <button aria-pressed={tableOpen} disabled={!hasTable} onClick={onTable}>属性</button>
        <WorkbenchMenu label="⋯" accessibleLabel={layer.name+'更多操作'} requestOpen={menuRequest?.id===layer.id?menuRequest.sequence:undefined}>
          {historyTools?.state&&<>
            <button onClick={()=>command({favorite:!flag?.favorite})}>{flag?.favorite?'取消收藏':'收藏图层'}</button>
            <button onClick={()=>command({locked:!locked})}>{locked?'解除锁定':'锁定图层'}</button>
            <button onClick={()=>setCopied({id:layer.id,kind:layer.resource.kind,style:layer.style})}>复制样式</button>
            <button disabled={locked||!copied||copied.id===layer.id||copied.kind!==layer.resource.kind} onClick={()=>command({style:copied?.style})}>粘贴样式</button>
            <button onClick={()=>{
              const v=window.prompt('输入比例尺分母范围，如 1000-50000。留空取消限制',flag?.scale?.[1]?flag.scale.join('-'):'');
              if(v===null)return;
              if(v.trim()&&!/^\d+\s*-\s*\d+$/.test(v.trim()))return window.alert('请用短横线分隔两个整数');
              command({scale:v.trim()?v.split('-').map(Number):[0,0]});
            }}>可见比例尺…</button>
            {!locked&&content?.descriptor?.geometry_types?.some((t:string)=>t.includes('Polygon'))&&<button onClick={()=>{
              const value=prompt('建筑高度（米）或高度字段名','30')?.trim();
              if(value)command({style:{extrusion:{enabled:true,...(Number.isFinite(Number(value))?{height:Number(value)}:{height_mode:'field',height_field:value})}}});
            }}>建筑拉伸…</button>}
          </>}
          <button disabled={locked} onClick={()=>setRename({id:layer.id,name:layer.name})}>重命名</button>
          <button disabled={!hasTable} onClick={()=>onExport(layer)}>导出图层</button>
          <button disabled={locked||!canRebind} onClick={()=>onRebind(layer)}>重新绑定</button>
          <button disabled={index===0} onClick={()=>onMove(layer,index-1)}>上移</button>
          <button disabled={index===layers.length-1} onClick={()=>onMove(layer,index+1)}>下移</button>
          <button disabled={index===0} onClick={()=>onMove(layer,0)}>置顶</button>
          <button disabled={index===layers.length-1} onClick={()=>onMove(layer,layers.length-1)}>置底</button>
          <button disabled={locked} onClick={()=>onRemove(layer)}>移除</button>
        </WorkbenchMenu>
      </div>}
      {selected===layer.id&&!locked&&onOpacity&&content&&(!paneTools?.manager.active||paneTools.manager.active.layers.some(e=>e.layer_id===layer.id))&&<label className="gs-layer-opacity">
        不透明度<input type="range" min="0" max="100" aria-label={layer.name+'不透明度'} value={Math.round((layer.style.opacity??1)*100)} onChange={e=>onOpacity(layer,+e.target.value/100)}/>
        <output>{Math.round((layer.style.opacity??1)*100)}%</output>
      </label>}
      {selected===layer.id&&!locked&&terrainId===layer.id&&onPalette&&<div className="gs-dem-palette" role="group" aria-label="地形配色">
        <button aria-pressed={layer.style.raster?.palette==='terrain'} onClick={()=>onPalette(layer,'terrain')}>地形色带</button>
        <button aria-pressed={layer.style.raster?.palette==='gray'} onClick={()=>onPalette(layer,'gray')}>灰度</button>
      </div>}
      {rename?.id===layer.id&&<form className="gs-layer-rename" onSubmit={event=>submitName(event,layer)} onKeyDown={event=>{if(event.key==='Escape')setRename(null);}}>
        <input aria-label="图层新名称" autoFocus maxLength={200} value={rename.name} onChange={event=>setRename({id:layer.id,name:event.target.value})}/>
        <button type="submit" disabled={!rename.name.trim()}>保存</button>
        <button type="button" onClick={()=>setRename(null)}>取消</button>
      </form>}
      {paneTools?.all&&<small>图面 {paneTools.manager.workspace?.panes.filter(p=>p.layers.some(l=>l.layer_id===layer.id)).map(p=>p.name).join('、')||'未分配'}</small>}
      {!!flag?.scale?.[1]&&<small>可见 1∶{flag.scale[0]} – 1∶{flag.scale[1]}</small>}
      {sourceStatus(layer)}
    </div>;
  }
  const {shown,ancestors,filtered,groupedEntries,buckets,ungrouped,ordered,count}=browseLayers(layers,contents,groups,grouped,query,scope,flags);
  function batch(visible:boolean){
    onBatchVisibility?.(Object.fromEntries(filtered.map(({layer})=>[layer.id,visible])));
  }
  return <>
    {paneTools&&<PaneActions tools={{...paneTools,ids,visibility:onBatchVisibility}} contents={contents}/>}
    {layers.length>0&&<div className="gs-layer-tools">
      <div className="gs-layer-search">
        <input type="search" aria-label="筛选工程图层" placeholder="名称、类型或坐标系" value={search} onChange={event=>setSearch(event.target.value)}/>
        <select aria-label="图层筛选条件" value={scope} onChange={e=>setScope(e.target.value)}>
          <option value="all">全部</option><option value="visible">可见</option><option value="hidden">隐藏</option>
          <option value="favorite">收藏</option><option value="locked">锁定</option><option value="vector">矢量</option><option value="raster">栅格</option><option value="wms">WMS</option>
        </select>
      </div>
      <div className="gs-layer-count"><span>{filtering?'匹配 ':'共 '}{filtered.length} 层 · 可见 {count}</span>
        {filtering?<button onClick={()=>{setSearch('');setScope('all');}}>清除筛选</button>:<span title="按住 Shift 连选，Command 或 Ctrl 多选">已选 {ids.length}</span>}
      </div>
      {layers.length>=2&&onBatchVisibility&&<div className="gs-layer-batch-bar" role="group" aria-label="图层批量显示控制">
        {onManage&&<button type="button" onClick={()=>onManage(ids)}>批量管理</button>}
        <button type="button" disabled={count===filtered.length} onClick={()=>batch(true)}>{filtering?'显示匹配':'全部显示'}</button>
        <button type="button" disabled={!count} onClick={()=>batch(false)}>{filtering?'隐藏匹配':'全部隐藏'}</button>
        {!filtering&&<button type="button" disabled={!ids.length} onClick={isolate}>{ids.length>1?'仅看所选':'仅看当前'}</button>}
        <button type="button" aria-pressed={grouped} onClick={()=>setGrouped(value=>!value)}>分组</button>
        {restore&&<button onClick={()=>{
          onBatchVisibility(Object.fromEntries(Object.entries(restore).filter(([id])=>available.has(id))));
          setRestore(null);
        }}>恢复显隐</button>}
      </div>}
    </div>}
    {filtering&&!filtered.length&&<p className="gs-empty">没有匹配的图层</p>}
    {!grouped&&shown.map(i=>{
      const group=groups[i];
      const items=buckets[i];
      const branch=groups.flatMap((_,k)=>k===i||ancestors[k].includes(i)?buckets[k]:[]);
      if(filtering&&!branch.length)return null;
      const change=(patch:Partial<typeof group>)=>paneTools?.manager.update(ws=>({...ws,groups:ws.groups.map((g,k)=>k===i?{...g,...patch}:g)}));
      return <section className="gs-layer-group" style={{marginLeft:Math.min(ancestors[i].length,4)*9}} key={i} onDragOver={e=>e.preventDefault()} onDrop={e=>{
        e.preventDefault();const key=drag.current;if(!key)return;drag.current=null;setDropTarget(null);
        paneTools?.manager.update(ws=>({...ws,groups:ws.groups.map((g,k)=>({...g,members:[...g.members.filter(m=>m!==key),...(k===i?[key]:[])]}))}));
      }}>
        <div className="gs-folder"><button title={group.name} onClick={()=>change({collapsed:!group.collapsed})}>{group.collapsed?'▸':'▾'} {group.name.split("/").at(-1)} ({branch.length})</button>
        <button onClick={()=>{const name=window.prompt('分组名称',group.name)?.trim();if(name&&name!==group.name&&!groups.some(g=>g.name===name))paneTools?.manager.update(ws=>({...ws,groups:ws.groups.map(g=>g.name===group.name||g.name.startsWith(group.name+'/')?{...g,name:name+g.name.slice(group.name.length)}:g)}));}}>改名</button>
        <button title="新建子分组" onClick={()=>{
          const child=prompt('子分组名称')?.trim(),name=group.name+'/'+child;
          if(child&&!child.includes('/')&&name.length<=200&&!groups.some(g=>g.name===name))paneTools?.manager.update(ws=>({...ws,groups:[...ws.groups,{name,members:[],collapsed:false}]}));
        }}>＋</button>
        <button disabled={!branch.length} onClick={()=>onBatchVisibility?.(Object.fromEntries(branch.map(({layer})=>[layer.id,!branch.every(x=>x.layer.visible)])))}>显隐</button>
        <button title="解除本组及子组，保留图层" onClick={()=>{
          if(groups.some(g=>g.name.startsWith(group.name+'/'))&&!window.confirm('解除本组和下属分组？图层会保留。'))return;
          paneTools?.manager.update(ws=>({...ws,groups:ws.groups.filter((g,k)=>k!==i&&!g.name.startsWith(group.name+'/'))}));
        }}>×</button></div>
        {(filtering||!group.collapsed)&&items.map(({layer,index})=>renderLayerRow(layer,index))}
      </section>;
    })}
    {grouped?groupedEntries.map(([group,items])=>{
      const visCount=items.filter(({layer})=>layer.visible).length;
      const groupAllVisible=visCount===items.length;
      return <details className="gs-layer-group" key={group} open>
        <summary>
          <span>{group} ({visCount}/{items.length})</span>
          {onBatchVisibility&&<button type="button" onClick={event=>{event.preventDefault();event.stopPropagation();onBatchVisibility(Object.fromEntries(items.map(({layer})=>[layer.id,!groupAllVisible])));}}>{groupAllVisible?'全隐':'全显'}</button>}
        </summary>
        {items.map(({layer,index})=>renderLayerRow(layer,index))}
      </details>;
    }):ungrouped.map(({layer,index})=>renderLayerRow(layer,index))}
  </>;
}
