import React,{useRef,useState} from 'react';
import type {Content,Layer} from './api';
import {WorkbenchMenu} from './WorkbenchMenu';

type Props={
  layers:Layer[];contents:Record<string,Content>;selected:string|null;canRebind:boolean;
  onSelect:(id:string)=>void;onChange:(layer:Layer,patch:Partial<Layer>)=>void;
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

export function LayerList({layers,contents,selected,canRebind,onSelect,onChange,onMove,onLocate,onTable,onStyle,onRebind,onExport,onRemove,sourceStatus}:Props){
  const [search,setSearch]=useState('');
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
  return <>
    {layers.length>=8&&<input type="search" aria-label="筛选工程图层" placeholder="筛选图层…" value={search} onChange={event=>setSearch(event.target.value)}/>}
    {layers.map((layer,index)=>{
      if(query&&!layer.name.toLocaleLowerCase().includes(query))return null;
      const content=contents[layer.id],hasTable=!!content&&content.kind!=='wms';
      return <div key={layer.id} className={'gs-layer'+(selected===layer.id?' selected':'')} data-drop={dropTarget===layer.id}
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
          <button className="gs-layername" draggable={!query} onDragStart={event=>{
            drag.current=layer.id;event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',layer.name);
          }} onDragEnd={()=>{drag.current=null;setDropTarget(null);}} onClick={()=>onSelect(layer.id)}>{layer.name}</button>
          <span className="gs-layer-symbol" style={{color:layer.style.color}} aria-hidden="true">{content?.kind==='raster'&&layer.style.raster?.mode==='single'?'▰':layerSymbol(layer,content)}</span>
        </div>
        {selected===layer.id&&<div className="gs-layer-actions">
          <button disabled={!content} onClick={()=>onLocate(layer.id)}>定位</button>
          <button onClick={onStyle}>样式</button>
          <button disabled={!hasTable} onClick={onTable}>属性</button>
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
        {sourceStatus(layer)}
      </div>;
    })}
  </>;
}
