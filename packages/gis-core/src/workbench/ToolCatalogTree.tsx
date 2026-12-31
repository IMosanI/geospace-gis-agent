import React,{useMemo,useState} from 'react';
import type {Tool} from './api';
import {toolName,toolDescription} from './api';
import {catalogKey,groupToolCatalog} from './toolCatalog.mjs';
import {supportsBrowser} from '../processing/contract.mjs';

export function ToolCatalogTree({entries,onRun,searching=false,compact=false,draggableTools=false}:{entries:Tool[];onRun:(tool:Tool)=>void;searching?:boolean;compact?:boolean;draggableTools?:boolean}){
  const [favorites,setFavorites]=useState<string[]>(()=>{
    try{return JSON.parse(localStorage.getItem('gs-tool-stars')||'[]');}catch{return [];}
  });
  function toggleStar(key:string){
    const next=favorites.includes(key)?favorites.filter(k=>k!==key):[key,...favorites];
    setFavorites(next);localStorage.setItem('gs-tool-stars',JSON.stringify(next));
  }
  const groups=useMemo(()=>groupToolCatalog(entries),[entries]);
  const [closed,setClosed]=useState<Set<string>>(()=>new Set(['box/management','box/conversion','box/cartography','box/extensions']));
  const allKeys=groups.flatMap(box=>['box/'+box.id,...box.sets.map(set=>'set/'+set.key)]);
  function expansion(key:string){
    const open=searching||!closed.has(key);
    return {open,onToggle:(event:React.SyntheticEvent<HTMLDetailsElement>)=>{const actual=event.currentTarget.open;if(searching||actual===open)return;setClosed(old=>{const next=new Set(old);if(actual)next.delete(key);else next.add(key);return next;});}};
  }
  return <div className={'gs-catalog'+(compact?' gs-catalog-compact':'')}>
    {!compact&&!searching&&favorites.length>0&&<div className="gs-tool-favorites">收藏 {entries.filter(tool=>favorites.includes(catalogKey(tool))).map(t=><button key={catalogKey(t)} onClick={()=>onRun(t)}>{toolName(t)}</button>)}</div>}
    <div className="gs-catalog-actions"><button onClick={()=>setClosed(new Set())} disabled={searching}>全部展开</button><button onClick={()=>setClosed(new Set(allKeys))} disabled={searching}>全部折叠</button></div>
    <div className="gs-catalog-tree" aria-label="按工具箱分类的分析工具">
      {groups.map(box=><details className="gs-catalog-box" key={box.id} {...expansion('box/'+box.id)}>
        <summary><span className="gs-catalog-folder" aria-hidden="true">▣</span><strong>{box.name}</strong><small>{box.count}</small></summary>
        {!compact&&<div className="gs-catalog-english">{box.english}</div>}
        {box.sets.map(set=><details className="gs-catalog-set" key={set.key} {...expansion('set/'+set.key)}>
          <summary><span>{set.name}</span><small>{set.tools.length}</small></summary>
          {set.tools.map(tool=><div className="gs-star-row" key={catalogKey(tool)}><button className="gs-catalog-tool" title={toolDescription(tool)} draggable={draggableTools||undefined} onDragStart={draggableTools?e=>{e.dataTransfer.setData('application/x-geospace-tool',tool.id);e.dataTransfer.effectAllowed='copy';}:undefined} onClick={()=>onRun(tool)}>
            <span className="gs-catalog-tool-icon" aria-hidden="true">⌁</span><span><strong>{toolName(tool)}</strong>{!compact&&<small>{toolDescription(tool)}</small>}{!compact&&supportsBrowser(tool)&&<em>可在浏览器计算</em>}</span>
          </button>{!compact&&<button className="gs-star" aria-pressed={favorites.includes(catalogKey(tool))} aria-label={'收藏'+toolName(tool)} onClick={()=>toggleStar(catalogKey(tool))}>{favorites.includes(catalogKey(tool))?'★':'☆'}</button>}</div>)}
        </details>)}
      </details>)}
    </div>
  </div>;
}
