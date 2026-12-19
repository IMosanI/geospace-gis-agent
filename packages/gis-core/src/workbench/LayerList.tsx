import React,{useRef,useState} from 'react';
import type {Content,Layer} from './api';
import {WorkbenchMenu} from './WorkbenchMenu';

import {PaneActions,type PaneTools} from './PaneActions';
type Props={
  paneTools?:Omit<PaneTools,'ids'>;
  layers:Layer[];contents:Record<string,Content>;selected:string|null;canRebind:boolean;
  styleOpen?:boolean;tableOpen?:boolean;
  onSelect:(id:string)=>void;onChange:(layer:Layer,patch:Partial<Layer>)=>void;
  onBatchVisibility?:(visibility:Record<string,boolean>)=>void;
  onMove:(layer:Layer,index:number)=>void;onLocate:(id:string)=>void;onTable:()=>void;onStyle:()=>void;
  onRebind:(layer:Layer)=>void;onExport:(layer:Layer)=>void;onRemove:(layer:Layer)=>void;
  sourceStatus:(layer:Layer)=>React.ReactNode;
};

function layerSymbol(layer:Layer,content:Content){
  if(layer.resource.kind==='wms')return '◎';
  if(content?.kind==='raster')return '▦';
  const types=content?.descriptor?.geometry_types||[];
  if(types.some((type:string)=>type.includes('Polygon')))return '■';
  if(types.some((type:string)=>type.includes('LineString')))return '╱';
  return '●';
}

function layerCategory(layer:Layer,content:Content){
  if(layer.resource.kind==='wms')return '在线底图 / WMS';
  const kind=content?.kind||(layer.resource.kind==='raster'?'raster':'vector');
  if(kind==='vector')return '矢量图层';
  const role=content?.descriptor?.role;
  if(['classification','mask'].includes(role)||/变化|掩膜|Otsu|滤波|分类/.test(layer.name))return '变化与分类栅格';
  if(['ndvi','ndwi','mndwi','ndbi','pca','enhanced'].includes(role)||/MNDWI|NDWI|NDVI|NDBI|指数|主成分/i.test(layer.name))return '光谱与指数栅格';
  return '遥感影像与栅格';
}

export function LayerList({paneTools,layers,contents,selected,canRebind,styleOpen=false,tableOpen=false,onSelect,onChange,onBatchVisibility,onMove,onLocate,onTable,onStyle,onRebind,onExport,onRemove,sourceStatus}:Props){
  const [multi,setMulti]=useState<string[]>([]);
  const ids=multi.includes(selected||'')?multi.filter(id=>layers.some(l=>l.id===id)):selected?[selected]:[];
  const groups=paneTools?.manager.workspace?.groups||[];
  function select(event:React.MouseEvent,layer:Layer,index:number){
    const start=layers.findIndex(l=>l.id===selected);
    let next=[layer.id];
    if(event.shiftKey&&start>=0)next=layers.slice(Math.min(index,start),Math.max(index,start)+1).map(l=>l.id);
    else if(event.ctrlKey||event.metaKey)next=ids.includes(layer.id)?ids.filter(k=>k!==layer.id):[...ids,layer.id];
    setMulti(next);onSelect(next.includes(layer.id)?layer.id:next.at(-1)||'');
  }
  const [search,setSearch]=useState('');
  const [grouped,setGrouped]=useState(false);
  const [rename,setRename]=useState<{id:string;name:string}|null>(null);
  const [menuRequest,setMenuRequest]=useState<{id:string;sequence:number}>();
  const drag=useRef<string|null>(null);
  const [dropTarget,setDropTarget]=useState<string|null>(null);
  const query=layers.length>=8?search.trim().toLocaleLowerCase():'';
  function submitName(event:React.FormEvent,layer:Layer){
    event.preventDefault();
    const name=rename?.name.trim();
    if(!name)return;
    setRename(null);
    if(name!==layer.name)onChange(layer,{name});
  }
  const allVisible=layers.length>0&&layers.every(l=>l.visible);
  const allHidden=layers.length>0&&layers.every(l=>!l.visible);
  function renderLayerRow(layer:Layer,index:number){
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
        drag.current=null;setDropTarget(null);
        if(source&&source.id!==layer.id)onMove(source,index);
      }}>
      <div>
        <input aria-label={layer.name+'可见性'} type="checkbox" checked={layer.visible} onChange={event=>onChange(layer,{visible:event.target.checked})}/>
        <button className="gs-layername" title={layer.name} draggable={!query&&!grouped} onDragStart={event=>{
          drag.current=layer.id;event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',layer.name);
        }} onDragEnd={()=>{drag.current=null;setDropTarget(null);}} onClick={e=>select(e,layer,index)}>{layer.name}</button>
        <span className="gs-layer-symbol" style={{color:layer.style.color}} aria-hidden="true">{content?.kind==='raster'&&layer.style.raster?.mode==='single'?'▰':layerSymbol(layer,content)}</span>
      </div>
      {selected===layer.id&&<div className="gs-layer-actions">
        <button disabled={!content} onClick={()=>onLocate(layer.id)}>定位</button>
        <button aria-pressed={styleOpen} onClick={onStyle}>样式</button>
        <button aria-pressed={tableOpen} disabled={!hasTable} onClick={onTable}>属性</button>
        <WorkbenchMenu label="⋯" accessibleLabel={layer.name+'更多操作'} requestOpen={menuRequest?.id===layer.id?menuRequest.sequence:undefined}>
          <button onClick={()=>setRename({id:layer.id,name:layer.name})}>重命名</button>
          <button disabled={!hasTable} onClick={()=>onExport(layer)}>导出图层</button>
          <button disabled={!canRebind} onClick={()=>onRebind(layer)}>重新绑定</button>
          <button disabled={index===0} onClick={()=>onMove(layer,index-1)}>上移</button>
          <button disabled={index===layers.length-1} onClick={()=>onMove(layer,index+1)}>下移</button>
          <button disabled={index===0} onClick={()=>onMove(layer,0)}>置顶</button>
          <button disabled={index===layers.length-1} onClick={()=>onMove(layer,layers.length-1)}>置底</button>
          <button onClick={()=>onRemove(layer)}>移除</button>
        </WorkbenchMenu>
      </div>}
      {rename?.id===layer.id&&<form className="gs-layer-rename" onSubmit={event=>submitName(event,layer)} onKeyDown={event=>{if(event.key==='Escape')setRename(null);}}>
        <input aria-label="图层新名称" autoFocus maxLength={200} value={rename.name} onChange={event=>setRename({id:layer.id,name:event.target.value})}/>
        <button type="submit" disabled={!rename.name.trim()}>保存</button>
        <button type="button" onClick={()=>setRename(null)}>取消</button>
      </form>}
      {paneTools?.all&&<small>图面 {paneTools.manager.workspace?.panes.filter(p=>p.layers.some(l=>l.layer_id===layer.id)).map(p=>p.name).join('、')||'未分配'}</small>}
      {sourceStatus(layer)}
    </div>;
  }
  const filtered=layers.map((layer,index)=>({layer,index})).filter(({layer})=>!query||layer.name.toLocaleLowerCase().includes(query));
  const groupedEntries=grouped?Array.from(filtered.reduce((map,item)=>{
    const group=layerCategory(item.layer,contents[item.layer.id]);
    const list=map.get(group)||[];
    list.push(item);
    map.set(group,list);
    return map;
  },new Map<string,Array<{layer:Layer;index:number}>>()).entries()):[];
  return <>
    {paneTools&&<PaneActions tools={{...paneTools,ids}} contents={contents}/>}
    {layers.length>=8&&<input type="search" aria-label="筛选工程图层" placeholder="筛选图层…" value={search} onChange={event=>setSearch(event.target.value)}/>}
    {layers.length>=2&&onBatchVisibility&&<div className="gs-layer-batch-bar" role="group" aria-label="图层批量显示控制">
      <button type="button" disabled={allVisible} onClick={()=>onBatchVisibility(Object.fromEntries(layers.map(l=>[l.id,true])))}>全部显示</button>
      <button type="button" disabled={allHidden} onClick={()=>onBatchVisibility(Object.fromEntries(layers.map(l=>[l.id,false])))}>全部隐藏</button>
      <button type="button" disabled={!selected} onClick={()=>selected&&onBatchVisibility(Object.fromEntries(layers.map(l=>[l.id,l.id===selected])))}>仅看当前</button>
      {layers.length>=4&&<button type="button" aria-pressed={grouped} onClick={()=>setGrouped(value=>!value)}>分组</button>}
    </div>}
    {!grouped&&groups.map((group,i)=>{
      const items=filtered.filter(({layer})=>group.members.includes(layer.id));
      const change=(patch:Partial<typeof group>)=>paneTools?.manager.update(ws=>({...ws,groups:ws.groups.map((g,k)=>k===i?{...g,...patch}:g)}));
      return <section className="gs-layer-group" key={i} onDragOver={e=>e.preventDefault()} onDrop={e=>{
        const key=drag.current;if(!key)return;drag.current=null;setDropTarget(null);
        paneTools?.manager.update(ws=>({...ws,groups:ws.groups.map((g,k)=>({...g,members:[...g.members.filter(m=>m!==key),...(k===i?[key]:[])]}))}));
      }}>
        <div><button onClick={()=>change({collapsed:!group.collapsed})}>{group.collapsed?'▸':'▾'} {group.name} ({items.length})</button>
        <button onClick={()=>{const name=window.prompt('分组名称',group.name)?.trim();if(name)change({name:name.slice(0,200)});}}>改名</button>
        <button onClick={()=>onBatchVisibility?.(Object.fromEntries(items.map(({layer})=>[layer.id,!items.every(x=>x.layer.visible)])))}>显隐</button>
        <button title="解除分组" onClick={()=>paneTools?.manager.update(ws=>({...ws,groups:ws.groups.filter((_,k)=>k!==i)}))}>×</button></div>
        {!group.collapsed&&items.map(({layer,index})=>renderLayerRow(layer,index))}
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
    }):filtered.filter(({layer})=>!groups.some(g=>g.members.includes(layer.id))).map(({layer,index})=>renderLayerRow(layer,index))}
  </>;
}
