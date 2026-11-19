import {inputPorts} from './referencePorts.mjs';
import React,{useRef,useState} from 'react';
const clamp=(value:number,min:number,max:number)=>Math.max(min,Math.min(max,value));
const wire=(a:{x:number;y:number},b:{x:number;y:number})=>{
 const offset=Math.max(48,Math.abs(b.x-a.x)/2);
 return `M ${a.x} ${a.y} C ${a.x+offset} ${a.y}, ${b.x-offset} ${b.y}, ${b.x} ${b.y}`;
};
export function ModelCanvas({graph,catalog,layers=[],selected,armed,statuses,onSelect,onMove,onArm,onConnect,onRemoveEdge,onError,layerKinds={}}:any){
 const scroll=useRef<HTMLDivElement>(null),canvas=useRef<HTMLDivElement>(null);
 const drag=useRef<any>(null),pan=useRef<any>(null),space=useRef(false),portDrag=useRef<string|null>(null),lastLinked=useRef(0);
 const [zoom,setZoom]=useState(1),[edgeId,setEdgeId]=useState<string|null>(null);
 const [preview,setPreview]=useState<{source:string;x:number;y:number}|null>(null);
 const [moving,setMoving]=useState<{id:string;x:number;y:number}|null>(null);
 const byId=new Map<string,any>(graph.nodes.map((n:any)=>[n.id,n])),tools=new Map<string,any>(catalog.map((t:any)=>[t.id,t]));
 const label=(node:any)=>node.label||(node.kind==='input'?layers.find((layer:any)=>layer.id===node.layer_id)?.name:tools.get(node.tool_id)?.name)||node.tool_id||node.id;
 const ports=(node:any)=>node.kind==='input'?[]:node.kind==='output'?[{name:'source',kind:'any'}]:inputPorts(tools.get(node.tool_id),node);
 const dimensions=(node:any)=>({width:208,height:96+ports(node).length*26});
 const width=Math.max(1000,...graph.nodes.map((n:any)=>n.position.x+260)),height=Math.max(650,...graph.nodes.map((n:any)=>n.position.y+dimensions(n).height+80));
 const position=(node:any)=>moving?.id===node.id?moving:node.position;
 function point(node:any,port?:string){const index=ports(node).findIndex((p:any)=>p.name===port),p=position(node);return {x:p.x+(port?0:208),y:p.y+(port?70+Math.max(index,0)*26:56)};}
 const outputKind=(node:any)=>node?.kind==='input'?layerKinds[node.layer_id]:tools.get(node?.tool_id)?.output_type;
 const from=preview?.source||armed;
 const compatible=(node:any,port:any)=>port.kind!=='cloud'&&node.id!==from&&(port.kind==='any'||outputKind(byId.get(from))===port.kind);
 const removable=graph.edges.some((edge:any)=>edge.id===edgeId);
 function removeSelected(){if(removable){onRemoveEdge(edgeId);setEdgeId(null);}}
 function movePort(event:React.PointerEvent){
  const source=portDrag.current,rect=canvas.current?.getBoundingClientRect();
  if(source&&rect)setPreview({source,x:(event.clientX-rect.left)/zoom,y:(event.clientY-rect.top)/zoom});
 }
 function finishPort(event:React.PointerEvent){
  const source=portDrag.current;
  portDrag.current=null;setPreview(null);
  const target=document.elementFromPoint?.(event.clientX,event.clientY)?.closest<HTMLElement>('[data-port]');
  if(source&&target?.dataset.node&&target.dataset.port){
   lastLinked.current=Date.now();onConnect(source,target.dataset.node,target.dataset.port);
  }
 }
 function fitCanvas(){
  const view=scroll.current;if(!view)return;
  setZoom(clamp(Math.min((view.clientWidth-24)/width,(view.clientHeight-24)/height),.4,1.5));
  view.scrollLeft=0;view.scrollTop=0;
 }
 return <div className="gs-model-viewport">
  <div ref={scroll} className="gs-model-scroll" aria-label="模型连接画板" tabIndex={0}
   onKeyDown={event=>{
    if(event.target!==event.currentTarget)return;
    if(event.key===' '){event.preventDefault();space.current=true;}
    if(['Delete','Backspace'].includes(event.key)&&removable){event.preventDefault();removeSelected();}
   }}
   onKeyUp={event=>{if(event.key===' ')space.current=false;}} onBlur={()=>{space.current=false;}}
   onPointerDownCapture={event=>{
    if(event.button!==1&&!(event.button===0&&space.current))return;
    event.preventDefault();event.stopPropagation();
    const view=event.currentTarget;
    pan.current={pointer:event.pointerId,x:event.clientX,y:event.clientY,left:view.scrollLeft,top:view.scrollTop};
    view.setPointerCapture?.(event.pointerId);
   }}
   onPointerMove={event=>{
    const start=pan.current;
    if(start?.pointer===event.pointerId){
     event.currentTarget.scrollLeft=start.left+start.x-event.clientX;
     event.currentTarget.scrollTop=start.top+start.y-event.clientY;
    }
   }}
   onLostPointerCapture={()=>{pan.current=null;}} onPointerUp={()=>{pan.current=null;}}
   onPointerCancel={()=>{pan.current=null;}}>
  <div className="gs-model-canvas-size" style={{width:width*zoom,height:height*zoom}}>
  <div ref={canvas} className="gs-model-canvas" style={{width,height,transform:`scale(${zoom})`}} onClick={e=>{if(e.target===e.currentTarget){onSelect(null);onArm(null);setEdgeId(null);}}}>
  <svg className="gs-model-edges" width={width} height={height} aria-label="模型连接">
   {graph.edges.map((edge:any)=>{
    const source=byId.get(edge.source),target=byId.get(edge.target);
    if(!source||!target)return null;
    const d=wire(point(source),point(target,edge.target_port));
    return <g key={edge.id}><path d={d} className={'gs-model-wire'+(edgeId===edge.id?' selected':'')}/><path d={d} className="gs-model-wire-hit" role="button" tabIndex={0} aria-pressed={edgeId===edge.id} aria-label={'选中连接 '+label(source)+' → '+label(target)+' '+edge.target_port} onClick={()=>setEdgeId(edge.id)} onKeyDown={event=>{
     if(['Enter',' '].includes(event.key)){event.preventDefault();setEdgeId(edge.id);}
     if(['Delete','Backspace'].includes(event.key)&&edgeId===edge.id){event.preventDefault();removeSelected();}
    }}/></g>;
   })}
   {preview&&byId.has(preview.source)&&<path d={wire(point(byId.get(preview.source)),preview)} className="gs-model-wire gs-model-wire-preview"/>}
  </svg>
  {!graph.nodes.length&&<div className="gs-model-empty"><h3>把分析步骤连接起来</h3><p>① 添加输入图层　② 添加处理工具　③ 连接并命名输出</p><p>点击或拖动右侧输出端口，再选择下一节点的输入端口。</p></div>}
  {graph.nodes.map((node:any)=>{const nodePorts=ports(node),size=dimensions(node),where=position(node);return <article key={node.id} className={'gs-model-node '+node.kind+(selected===node.id?' selected':'')+(armed===node.id?' armed':'')} style={{left:where.x,top:where.y,width:size.width,minHeight:size.height}} onClick={()=>onSelect(node.id)}>
   <div className="gs-model-node-title" tabIndex={0} aria-label={'移动节点 '+label(node)} onPointerDown={e=>{if(e.button!==0)return;onSelect(node.id);drag.current={id:node.id,pointer:e.pointerId,x:e.clientX,y:e.clientY,origin:node.position};e.currentTarget.setPointerCapture?.(e.pointerId);e.preventDefault();}} onPointerMove={e=>{const current=drag.current;if(!current||current.pointer!==e.pointerId)return;const next={id:current.id,x:clamp(current.origin.x+(e.clientX-current.x)/zoom,0,20000),y:clamp(current.origin.y+(e.clientY-current.y)/zoom,0,20000)};current.next=next;setMoving(next);}} onPointerUp={e=>{const next=drag.current?.next;drag.current=null;setMoving(null);if(next)onMove(next.id,{x:next.x,y:next.y});if(e.currentTarget.hasPointerCapture?.(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId);}} onPointerCancel={()=>{drag.current=null;setMoving(null);}} onLostPointerCapture={()=>{drag.current=null;setMoving(null);}} onKeyDown={e=>{if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key))return;e.preventDefault();const d=e.shiftKey?40:10;onMove(node.id,{x:clamp(node.position.x+(e.key==='ArrowLeft'?-d:e.key==='ArrowRight'?d:0),0,20000),y:clamp(node.position.y+(e.key==='ArrowUp'?-d:e.key==='ArrowDown'?d:0),0,20000)});}}><span>{node.kind==='input'?'↳ 输入':node.kind==='output'?'↴ 输出':'◇ 处理'}</span><small>{statuses[node.id]||''}</small></div>
   <strong className="gs-model-node-label">{label(node)}</strong>
   {nodePorts.map((port:any,index:number)=><div key={port.name} className="gs-model-node-port" style={{top:58+index*26}}><button data-node={node.id} data-port={port.name} data-kind={port.kind} data-compatible={from?compatible(node,port):undefined} disabled={port.kind==='cloud'} className={'gs-model-port '+(graph.edges.some((e:any)=>e.target===node.id&&e.target_port===port.name)?'connected':'')} aria-label={'连接到 '+label(node)+' '+port.name} title={port.kind==='cloud'?'固定云场景；在右侧参数栏选择':(port.kind==='raster'?'栅格':port.kind==='vector'?'矢量':'成果')+'输入；点击或拖入输出端口'} onClick={e=>{e.stopPropagation();if(Date.now()-lastLinked.current<250)return;if(armed)onConnect(armed,node.id,port.name);else onError('先选择上游节点右侧的输出端口');}}>○</button><span>{port.kind==='cloud'?'固定云场景':port.name==='source'?'输入数据':port.name==='left'?'输入图层':port.name==='right'?'裁剪区域':port.name}</span></div>)}
   {node.kind!=='output'&&<button className="gs-model-port gs-model-output-port" data-kind={outputKind(node)} aria-label={'选择 '+label(node)+' 的输出端口'} title="拖到下一节点的输入端口，或先点击此处再点击目标输入端口" onClick={e=>{e.stopPropagation();if(Date.now()-lastLinked.current<250)return;onArm(armed===node.id?null:node.id);}} onPointerDown={e=>{if(e.button!==0)return;portDrag.current=node.id;e.currentTarget.setPointerCapture?.(e.pointerId);}} onPointerMove={movePort} onPointerUp={finishPort} onPointerCancel={()=>{portDrag.current=null;setPreview(null);}} onLostPointerCapture={()=>{portDrag.current=null;setPreview(null);}}>○</button>}
  </article>;})}
 </div></div></div>
 <div className="gs-model-zoom" role="group" aria-label="画布视口">
  {removable&&<button onClick={removeSelected}>删除选中连接</button>}
  <button aria-label="缩小画布" disabled={zoom<=.4} onClick={()=>setZoom(value=>clamp(value-.1,.4,1.5))}>−</button>
  <button aria-label="还原画布缩放" onClick={()=>setZoom(1)}>{Math.round(zoom*100)}%</button>
  <button aria-label="放大画布" disabled={zoom>=1.5} onClick={()=>setZoom(value=>clamp(value+.1,.4,1.5))}>＋</button>
  <button onClick={fitCanvas}>适应窗口</button>
 </div></div>;
}
