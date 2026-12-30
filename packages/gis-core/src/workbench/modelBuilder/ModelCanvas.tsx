import {outputKind} from './processing.mjs';
import React,{useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {
  DATA_KIND_LABELS,
  PARAM_TYPE_LABELS,
  inputPorts,
  paramTypeCompatible,
  toolParameterFields,
} from './referencePorts.mjs';
import {
  COLLAPSED_HEIGHT,
  GROUP_COLORS,
  estimateNodeBox,
  fallbackPortPoint,
  nodesInGroup,
  snapCoord,
  toolCategoryTone,
  wireGeometry,
} from './nodeLayout.mjs';
import {InputNodeBody,OutputNodeBody,ParamNodeBody,ToolNodeBody} from './NodeWidgets';
import {CanvasSearchMenu,NodeContextMenu,type NodeContextState,type SearchMenuState} from './CanvasSearchMenu';

const MIN_ZOOM=0.1;
const MAX_ZOOM=4;
const clamp=(value:number,min:number,max:number)=>Math.max(min,Math.min(max,value));
function clearTextSelection(){
  try{window.getSelection?.()?.removeAllRanges?.();}catch{}
}
function isInteractiveSurface(target:HTMLElement|null){
  return Boolean(target?.closest?.('.gs-model-node,.gs-model-group,.gs-model-note,.gs-model-search-menu,.gs-model-context-menu,.gs-model-zoom,.gs-model-minimap,.gs-model-wire-hit,.gs-model-wire-delete'));
}

type WirePreview = {
  direction: 'from-output' | 'from-input';
  nodeId: string;
  port?: string;
  kind: string;
  role: 'data' | 'param';
  fieldLabel?: string;
  x: number;
  y: number;
};

export function ModelCanvas({
  graph,
  catalog,
  layers=[],
  contents={},
  cloudScenes=[],
  layerKinds={},
  issues=[],
  selected,
  selectedIds=[],
  armed,
  statuses={},
  rawStepStatuses={},
  outputsByNode={},
  viewportRef,
  onSelect,
  onSelectMany,
  onMoveNodes,
  onChangeNode,
  onArm,
  onConnect,
  onDisconnect,
  onRemoveEdge,
  onRemoveNodes,
  onDuplicateNodes,
  onSpawnFromMenu,
  onSpawnInputForPort,
  onExtractParam,
  onKeep,
  onOpenInspector,
  onUpdateGroup,
  onRemoveGroup,
  onWrapGroup,
  onUpdateNote,
  onRemoveNote,
  onShowResult,
  onDownloadArtifact,
  onError,
}:any){
  const viewport=useRef<HTMLDivElement>(null);
  const scroll=useRef<HTMLDivElement>(null);
  const canvas=useRef<HTMLDivElement>(null);

  const nodeRefs=useRef<Map<string,HTMLElement>>(new Map());
  const portRefs=useRef<Map<string,HTMLElement>>(new Map());
  const [portOffsets,setPortOffsets]=useState<Record<string,Record<string,{dx:number;dy:number}>>>({});

  const drag=useRef<any>(null);
  const groupDrag=useRef<any>(null);
  const noteDrag=useRef<any>(null);
  const pan=useRef<any>(null);
  const marqueeRef=useRef<any>(null);
  const space=useRef(false);
  const portDrag=useRef<any>(null);
  const lastLinked=useRef(0);
  const lastPanned=useRef(0);

  const [camera,setCamera]=useState({x:0,y:0,zoom:1});
  const cameraRef=useRef(camera);
  cameraRef.current=camera;
  const [isResetting,setIsResetting]=useState(false);
  const resetTimer=useRef<ReturnType<typeof setTimeout>|null>(null);

  const [snapToGrid,setSnapToGrid]=useState(true);
  const [minimapOpen,setMinimapOpen]=useState(false);
  const [edgeId,setEdgeId]=useState<string|null>(null);
  const [focusedNoteId,setFocusedNoteId]=useState<string|null>(null);
  const [sentBackNotes,setSentBackNotes]=useState<Set<string>>(()=>new Set());
  const [preview,setPreview]=useState<WirePreview|null>(null);
  const [movingNodes,setMovingNodes]=useState<Record<string,{x:number;y:number}>|null>(null);
  const [movingGroup,setMovingGroup]=useState<{id:string;position:{x:number;y:number};size:{width:number;height:number}}|null>(null);
  const [movingNote,setMovingNote]=useState<{id:string;position:{x:number;y:number};size:{width:number;height:number}}|null>(null);
  const [marquee,setMarquee]=useState<{x:number;y:number;width:number;height:number}|null>(null);
  const [searchMenu,setSearchMenu]=useState<SearchMenuState|null>(null);
  const [contextMenu,setContextMenu]=useState<NodeContextState|null>(null);
  const [isPanning,setIsPanning]=useState(false);

  useEffect(()=>()=>{if(resetTimer.current)clearTimeout(resetTimer.current);},[]);

  const cancelResetTransition=useCallback(()=>{
    if(resetTimer.current){
      clearTimeout(resetTimer.current);
      resetTimer.current=null;
    }
    setIsResetting(false);
  },[]);

  const stageSize=useCallback(()=>({
    width:scroll.current?.clientWidth||960,
    height:scroll.current?.clientHeight||600,
  }),[]);

  const byId=useMemo(()=>new Map<string,any>(graph.nodes.map((n:any)=>[n.id,n])),[graph.nodes]);
  const tools=useMemo(()=>new Map<string,any>(catalog.map((t:any)=>[t.id,t])),[catalog]);
  const selectedSet=useMemo(()=>new Set<string>(selectedIds.length?selectedIds:selected?[selected]:[]),[selectedIds,selected]);
  const groups=graph.groups||[];
  const notes=graph.notes||[];

  const label=useCallback((node:any)=>node.label||(node.kind==='input'?layers.find((layer:any)=>layer.id===node.layer_id)?.name:node.kind==='param'?'共享参数':tools.get(node.tool_id)?.name)||node.tool_id||node.id,[layers,tools]);
  const outputKind=useCallback((node:any)=>{
    if(!node)return undefined;
    if(node.kind==='input')return layerKinds[node.layer_id];
    if(node.kind==='param')return node.value_type||'number';
    if(node.kind==='tool')return outputKind(tools.get(node.tool_id),node);
    return undefined;
  },[layerKinds,tools]);

  const sizeOf=useCallback((node:any)=>estimateNodeBox(node,tools.get(node.tool_id),graph.edges),[tools,graph.edges]);
  const positionOf=useCallback((node:any)=>movingNodes?.[node.id]||node.position,[movingNodes]);

  const canvasBounds=useMemo(()=>{
    let maxX=1200,maxY=740;
    for(const n of graph.nodes){
      const box=sizeOf(n);
      maxX=Math.max(maxX,n.position.x+box.width+220);
      maxY=Math.max(maxY,n.position.y+box.height+180);
    }
    for(const g of groups){
      maxX=Math.max(maxX,g.position.x+g.size.width+160);
      maxY=Math.max(maxY,g.position.y+g.size.height+160);
    }
    for(const note of notes){
      maxX=Math.max(maxX,note.position.x+note.size.width+160);
      maxY=Math.max(maxY,note.position.y+note.size.height+160);
    }
    return {width:maxX,height:maxY};
  },[graph.nodes,groups,notes,sizeOf]);

  useEffect(()=>{
    if(!viewportRef)return;
    viewportRef.current={
      centerPoint:()=>{
        const cur=cameraRef.current;
        const {width,height}=stageSize();
        return {
          x:clamp(Math.round((width*0.42-cur.x)/cur.zoom),24,19500),
          y:clamp(Math.round((height*0.35-cur.y)/cur.zoom),24,19500),
        };
      },
      openSearchAtCenter:()=>{
        const view=viewport.current;
        if(!view)return;
        const cur=cameraRef.current;
        const {width,height}=stageSize();
        const vw=view.clientWidth||width;
        const vh=view.clientHeight||height;
        const cx=clamp(Math.round((width*0.45-cur.x)/cur.zoom),24,19500);
        const cy=clamp(Math.round((height*0.35-cur.y)/cur.zoom),24,19500);
        setContextMenu(null);
        setSearchMenu({
          screenX:clamp(Math.round(vw/2-145),12,Math.max(12,vw-300)),
          screenY:clamp(Math.round(vh*0.2),12,Math.max(12,vh-340)),
          canvasX:cx,
          canvasY:cy,
        });
      },
    };
  },[viewportRef,stageSize]);

  const measurePorts=useCallback(()=>{
    const currentZoom=cameraRef.current.zoom||1;
    const next:Record<string,Record<string,{dx:number;dy:number}>>={};
    let hasMeasurements=false;
    for(const node of graph.nodes){
      const el=nodeRefs.current.get(node.id);
      if(!el)continue;
      const nr=el.getBoundingClientRect();
      if(!nr.width||!nr.height)continue;
      hasMeasurements=true;
      const map:Record<string,{dx:number;dy:number}>={};
      for(const [key,portEl] of portRefs.current.entries()){
        if(!key.startsWith(node.id+'::'))continue;
        const portName=key.slice(node.id.length+2);
        const pr=portEl.getBoundingClientRect();
        if(!pr.width&&!pr.height)continue;
        map[portName]={
          dx:(pr.left+pr.width/2-nr.left)/currentZoom,
          dy:(pr.top+pr.height/2-nr.top)/currentZoom,
        };
      }
      next[node.id]=map;
    }
    if(!hasMeasurements)return;
    setPortOffsets(prev=>{
      const prevKeys=Object.keys(prev),nextKeys=Object.keys(next);
      if(prevKeys.length===nextKeys.length){
        let same=true;
        for(const id of nextKeys){
          const a=prev[id],b=next[id];
          if(!a||Object.keys(a).length!==Object.keys(b).length){same=false;break;}
          for(const pk of Object.keys(b)){
            if(!a[pk]||Math.abs(a[pk].dx-b[pk].dx)>0.6||Math.abs(a[pk].dy-b[pk].dy)>0.6){same=false;break;}
          }
          if(!same)break;
        }
        if(same)return prev;
      }
      return next;
    });
  },[graph.nodes]);

  useLayoutEffect(()=>{
    measurePorts();
    if(typeof ResizeObserver==='undefined')return;
    const observer=new ResizeObserver(()=>measurePorts());
    for(const el of nodeRefs.current.values())observer.observe(el);
    return()=>observer.disconnect();
  },[measurePorts,graph.nodes,graph.edges]);

  const point=useCallback((node:any,portKey?:string,isOutput=false)=>{
    const pos=positionOf(node);
    const box=sizeOf(node);
    if(node.collapsed){
      return {x:pos.x+(isOutput?box.width:0),y:pos.y+COLLAPSED_HEIGHT/2};
    }
    const key=isOutput?'__out__':(portKey||'source');
    const measured=portOffsets[node.id]?.[key];
    if(measured)return {x:pos.x+measured.dx,y:pos.y+measured.dy};
    return fallbackPortPoint({...node,position:pos},tools.get(node.tool_id),portKey,isOutput,graph.edges);
  },[positionOf,sizeOf,portOffsets,tools,graph.edges]);

  const screenToCanvas=useCallback((clientX:number,clientY:number,clampToWorld=false)=>{
    const rect=scroll.current?.getBoundingClientRect();
    if(!rect)return {x:80,y:80};
    const cur=cameraRef.current;
    const rawX=(clientX-rect.left-cur.x)/cur.zoom;
    const rawY=(clientY-rect.top-cur.y)/cur.zoom;
    return clampToWorld?{x:clamp(rawX,0,20000),y:clamp(rawY,0,20000)}:{x:rawX,y:rawY};
  },[]);

  const openSearchAt=useCallback((clientX:number,clientY:number,wire?:SearchMenuState['wire'])=>{
    const vpRect=viewport.current?.getBoundingClientRect();
    const pos=screenToCanvas(clientX,clientY,true);
    const rawX=vpRect?clientX-vpRect.left:40;
    const rawY=vpRect?clientY-vpRect.top:40;
    const maxW=vpRect?.width||600;
    const maxH=vpRect?.height||400;
    setContextMenu(null);
    setSearchMenu({
      screenX:clamp(rawX,10,Math.max(10,maxW-300)),
      screenY:clamp(rawY,10,Math.max(10,maxH-340)),
      canvasX:Math.round(pos.x),
      canvasY:Math.round(pos.y),
      wire,
    });
  },[screenToCanvas]);

  const activeSource=preview?.direction==='from-output'?preview.nodeId:armed;
  const activeInputTarget=preview?.direction==='from-input'?preview:null;

  const isInputCompatible=useCallback((node:any,port:{name:string;kind:string;role:'data'|'param'})=>{
    if(!activeSource)return undefined;
    if(node.id===activeSource)return false;
    const src=byId.get(activeSource);
    if(!src)return false;
    if(src.kind==='param'){
      return port.role==='param'&&paramTypeCompatible(src.value_type,port.kind);
    }
    if(port.role!=='data'||port.kind==='cloud')return false;
    return port.kind==='any'||outputKind(src)===port.kind;
  },[activeSource,byId,outputKind]);

  const isOutputCompatible=useCallback((node:any)=>{
    if(!activeInputTarget)return undefined;
    if(node.id===activeInputTarget.nodeId)return false;
    if(activeInputTarget.role==='param'){
      return node.kind==='param'&&paramTypeCompatible(node.value_type,activeInputTarget.kind);
    }
    if(node.kind==='param'||node.kind==='output')return false;
    return activeInputTarget.kind==='any'||outputKind(node)===activeInputTarget.kind;
  },[activeInputTarget,outputKind]);

  const removable=graph.edges.some((edge:any)=>edge.id===edgeId);
  function removeSelectedEdge(){if(removable){onRemoveEdge(edgeId);setEdgeId(null);}}

  function startPortDrag(event:React.PointerEvent,info:{direction:'from-output'|'from-input';nodeId:string;port?:string;kind:string;role:'data'|'param';fieldLabel?:string}){
    if(event.button!==0)return;
    event.stopPropagation();
    clearTextSelection();
    const startPos=screenToCanvas(event.clientX,event.clientY);
    portDrag.current={...info,pointer:event.pointerId,startClientX:event.clientX,startClientY:event.clientY,moved:false,startPos};
    event.currentTarget.setPointerCapture?.(event.pointerId);
  }

  function movePortDrag(event:React.PointerEvent){
    const current=portDrag.current;
    if(!current||current.pointer!==event.pointerId)return;
    const dist=Math.hypot(event.clientX-current.startClientX,event.clientY-current.startClientY);
    if(!current.moved&&dist<7)return;
    if(!current.moved){
      current.moved=true;
      clearTextSelection();
      if(current.direction==='from-input'){
        const existing=graph.edges.find((e:any)=>e.target===current.nodeId&&e.target_port===current.port);
        if(existing){
          current.detachedEdge=existing;
          onDisconnect(current.nodeId,current.port);
        }
      }
    }
    const pos=screenToCanvas(event.clientX,event.clientY);
    setPreview({
      direction:current.direction,
      nodeId:current.nodeId,
      port:current.port,
      kind:current.kind,
      role:current.role,
      fieldLabel:current.fieldLabel,
      x:pos.x,
      y:pos.y,
    });
  }

  function finishPortDrag(event:React.PointerEvent){
    const current=portDrag.current;
    if(!current||current.pointer!==event.pointerId)return;
    portDrag.current=null;
    setPreview(null);
    if(event.currentTarget.hasPointerCapture?.(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
    if(!current.moved)return;

    lastLinked.current=Date.now();
    const hit=document.elementFromPoint?.(event.clientX,event.clientY);
    if(current.direction==='from-output'){
      const targetPortEl=hit?.closest<HTMLElement>('[data-port]');
      if(targetPortEl?.dataset.node&&targetPortEl.dataset.port){
        onConnect(current.nodeId,targetPortEl.dataset.node,targetPortEl.dataset.port);
        return;
      }
      // Dropped onto empty canvas -> open compatible downstream node menu!
      if(!hit?.closest('.gs-model-node')){
        openSearchAt(event.clientX,event.clientY,{
          direction:'from-output',
          nodeId:current.nodeId,
          kind:current.kind,
          role:current.role,
        });
      }
    }else{
      const sourceOutEl=hit?.closest<HTMLElement>('[data-output-node]');
      if(sourceOutEl?.dataset.outputNode){
        onConnect(sourceOutEl.dataset.outputNode,current.nodeId,current.port);
        return;
      }
      if(!hit?.closest('.gs-model-node')){
        openSearchAt(event.clientX,event.clientY,{
          direction:'from-input',
          nodeId:current.nodeId,
          port:current.port,
          kind:current.kind,
          role:current.role,
          fieldLabel:current.fieldLabel,
        });
      }
    }
  }

  function cancelPortDrag(){
    portDrag.current=null;
    setPreview(null);
  }

  useEffect(()=>{
    const view=scroll.current;
    if(!view)return;
    const onNativeWheel=(event:WheelEvent)=>{
      const target=event.target as HTMLElement|null;
      const scrollable=target?.closest?.('textarea,.gs-model-search-list');
      if(scrollable&&scrollable.scrollHeight>scrollable.clientHeight)return;
      event.preventDefault();
      cancelResetTransition();
      const unit=event.deltaMode===1?16:event.deltaMode===2?240:1;
      const dx=(event.deltaX||0)*unit;
      const dy=(event.deltaY||0)*unit;
      if(dy===0){
        if(dx!==0){
          const cur=cameraRef.current;
          const nextCamera={...cur,x:cur.x-dx};
          cameraRef.current=nextCamera;
          setCamera(nextCamera);
        }
        return;
      }
      const cur=cameraRef.current;
      const rect=view.getBoundingClientRect();
      const pointerX=rect.width>0?event.clientX-rect.left:stageSize().width/2;
      const pointerY=rect.height>0?event.clientY-rect.top:stageSize().height/2;
      const worldX=(pointerX-cur.x)/cur.zoom;
      const worldY=(pointerY-cur.y)/cur.zoom;
      const clampedDy=clamp(dy,-180,180);
      const sensitivity=event.ctrlKey?0.008:0.0016;
      const factor=Math.exp(-clampedDy*sensitivity);
      const nextZoom=clamp(cur.zoom*factor,MIN_ZOOM,MAX_ZOOM);
      if(Math.abs(nextZoom-cur.zoom)<1e-6)return;
      const nextCamera={
        x:pointerX-worldX*nextZoom,
        y:pointerY-worldY*nextZoom,
        zoom:nextZoom,
      };
      cameraRef.current=nextCamera;
      setCamera(nextCamera);
    };
    view.addEventListener('wheel',onNativeWheel,{passive:false});
    return()=>view.removeEventListener('wheel',onNativeWheel);
  },[cancelResetTransition,stageSize]);

  const resetView=useCallback(()=>{
    if(resetTimer.current)clearTimeout(resetTimer.current);
    setIsResetting(true);
    resetTimer.current=setTimeout(()=>{
      resetTimer.current=null;
      setIsResetting(false);
    },200);
    if(!graph.nodes.length&&!groups.length&&!notes.length){
      const nextCamera={x:0,y:0,zoom:1};
      cameraRef.current=nextCamera;
      setCamera(nextCamera);
      return;
    }
    let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
    for(const n of graph.nodes){
      const box=sizeOf(n);
      const el=nodeRefs.current.get(n.id);
      const w=el?.offsetWidth||box.width;
      const h=el?.offsetHeight||box.height;
      minX=Math.min(minX,n.position.x);
      minY=Math.min(minY,n.position.y);
      maxX=Math.max(maxX,n.position.x+w);
      maxY=Math.max(maxY,n.position.y+h);
    }
    for(const g of groups){
      minX=Math.min(minX,g.position.x);
      minY=Math.min(minY,g.position.y);
      maxX=Math.max(maxX,g.position.x+g.size.width);
      maxY=Math.max(maxY,g.position.y+g.size.height);
    }
    for(const note of notes){
      minX=Math.min(minX,note.position.x);
      minY=Math.min(minY,note.position.y);
      maxX=Math.max(maxX,note.position.x+note.size.width);
      maxY=Math.max(maxY,note.position.y+note.size.height);
    }
    const {width:vw,height:vh}=stageSize();
    const pad=40;
    const spanW=Math.max(1,maxX-minX+pad*2);
    const spanH=Math.max(1,maxY-minY+pad*2);
    const nextZoom=clamp(Math.min(vw/spanW,vh/spanH),MIN_ZOOM,1);
    const centerX=(minX+maxX)/2;
    const centerY=(minY+maxY)/2;
    const nextCamera={
      x:vw/2-centerX*nextZoom,
      y:vh/2-centerY*nextZoom,
      zoom:nextZoom,
    };
    cameraRef.current=nextCamera;
    setCamera(nextCamera);
  },[graph.nodes,groups,notes,sizeOf,stageSize]);

  const lastDragged=useRef(0);

  function startNodeDrag(event:React.PointerEvent,node:any){
    if(event.button!==0)return;
    clearTextSelection();
    const already=selectedSet.has(node.id);
    if(!event.shiftKey&&!already){
      onSelect(node.id);
    }
    const movingIds=already&&selectedSet.size>1?[...selectedSet]:[node.id];
    const origins:Record<string,{x:number;y:number}>={};
    for(const id of movingIds){
      const item=byId.get(id);
      if(item)origins[id]={...item.position};
    }
    drag.current={pointer:event.pointerId,x:event.clientX,y:event.clientY,origins,next:null,moved:false};
    event.currentTarget.setPointerCapture?.(event.pointerId);
    event.preventDefault();
  }

  function moveNodeDrag(event:React.PointerEvent){
    const current=drag.current;
    if(!current||current.pointer!==event.pointerId)return;
    if(Math.hypot(event.clientX-current.x,event.clientY-current.y)>3)current.moved=true;
    if(!current.moved)return;
    const curZoom=cameraRef.current.zoom||1;
    const dx=(event.clientX-current.x)/curZoom;
    const dy=(event.clientY-current.y)/curZoom;
    const next:Record<string,{x:number;y:number}>={};
    for(const [id,origin] of Object.entries<any>(current.origins)){
      next[id]={
        x:clamp(snapCoord(origin.x+dx,snapToGrid),0,20000),
        y:clamp(snapCoord(origin.y+dy,snapToGrid),0,20000),
      };
    }
    current.next=next;
    setMovingNodes(next);
  }

  function finishNodeDrag(event:React.PointerEvent){
    const cur=drag.current;
    drag.current=null;
    setMovingNodes(null);
    if(cur?.moved){
      lastDragged.current=Date.now();
      if(cur.next)onMoveNodes(cur.next);
    }
    if(event.currentTarget.hasPointerCapture?.(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
  }

  function startGroupMove(event:React.PointerEvent,group:any,mode:'move'|'resize'){
    if(event.button!==0)return;
    event.stopPropagation();
    clearTextSelection();
    const containedIds=mode==='move'?nodesInGroup(group,graph.nodes,sizeOf):[];
    const nodeOrigins:Record<string,{x:number;y:number}>={};
    for(const id of containedIds){
      const n=byId.get(id);
      if(n)nodeOrigins[id]={...n.position};
    }
    groupDrag.current={
      id:group.id,mode,pointer:event.pointerId,x:event.clientX,y:event.clientY,
      originPos:{...group.position},originSize:{...group.size},nodeOrigins,nextGroup:null,nextNodes:null,
    };
    event.currentTarget.setPointerCapture?.(event.pointerId);
    event.preventDefault();
  }

  function moveGroupDrag(event:React.PointerEvent){
    const cur=groupDrag.current;
    if(!cur||cur.pointer!==event.pointerId)return;
    const curZoom=cameraRef.current.zoom||1;
    const dx=(event.clientX-cur.x)/curZoom;
    const dy=(event.clientY-cur.y)/curZoom;
    if(cur.mode==='move'){
      const gx=clamp(snapCoord(cur.originPos.x+dx,snapToGrid),0,20000);
      const gy=clamp(snapCoord(cur.originPos.y+dy,snapToGrid),0,20000);
      const actualDx=gx-cur.originPos.x,actualDy=gy-cur.originPos.y;
      cur.nextGroup={id:cur.id,position:{x:gx,y:gy},size:cur.originSize};
      setMovingGroup(cur.nextGroup);
      if(Object.keys(cur.nodeOrigins).length){
        const nextNodes:Record<string,{x:number;y:number}>={};
        for(const [id,origin] of Object.entries<any>(cur.nodeOrigins)){
          nextNodes[id]={x:clamp(origin.x+actualDx,0,20000),y:clamp(origin.y+actualDy,0,20000)};
        }
        cur.nextNodes=nextNodes;
        setMovingNodes(nextNodes);
      }
    }else{
      cur.nextGroup={
        id:cur.id,
        position:cur.originPos,
        size:{
          width:clamp(snapCoord(cur.originSize.width+dx,snapToGrid),160,6000),
          height:clamp(snapCoord(cur.originSize.height+dy,snapToGrid),100,6000),
        },
      };
      setMovingGroup(cur.nextGroup);
    }
  }

  function finishGroupDrag(event:React.PointerEvent){
    const cur=groupDrag.current;
    groupDrag.current=null;
    setMovingGroup(null);
    setMovingNodes(null);
    if(cur?.nextGroup){
      onUpdateGroup(cur.id,{position:cur.nextGroup.position,size:cur.nextGroup.size},cur.nextNodes);
    }
    if(event.currentTarget.hasPointerCapture?.(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
  }

  function startNoteDrag(event:React.PointerEvent,note:any,mode:'move'|'resize'){
    if(event.button!==0)return;
    event.stopPropagation();
    clearTextSelection();
    noteDrag.current={
      id:note.id,mode,pointer:event.pointerId,x:event.clientX,y:event.clientY,
      originPos:{...note.position},originSize:{...note.size},next:null,
    };
    event.currentTarget.setPointerCapture?.(event.pointerId);
    event.preventDefault();
  }

  function moveNoteDrag(event:React.PointerEvent){
    const cur=noteDrag.current;
    if(!cur||cur.pointer!==event.pointerId)return;
    const curZoom=cameraRef.current.zoom||1;
    const dx=(event.clientX-cur.x)/curZoom;
    const dy=(event.clientY-cur.y)/curZoom;
    cur.next=cur.mode==='move'
      ?{id:cur.id,position:{x:clamp(snapCoord(cur.originPos.x+dx,snapToGrid),0,20000),y:clamp(snapCoord(cur.originPos.y+dy,snapToGrid),0,20000)},size:cur.originSize}
      :{id:cur.id,position:cur.originPos,size:{width:clamp(snapCoord(cur.originSize.width+dx,snapToGrid),160,6000),height:clamp(snapCoord(cur.originSize.height+dy,snapToGrid),90,6000)}};
    setMovingNote(cur.next);
  }

  function finishNoteDrag(event:React.PointerEvent){
    const next=noteDrag.current?.next;
    noteDrag.current=null;
    setMovingNote(null);
    if(next)onUpdateNote(next.id,{position:next.position,size:next.size});
    if(event.currentTarget.hasPointerCapture?.(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
  }

  const registerPortRef=useCallback((nodeId:string,portKey:string)=>(el:HTMLElement|null)=>{
    const key=nodeId+'::'+portKey;
    if(el)portRefs.current.set(key,el);
    else portRefs.current.delete(key);
  },[]);

  function renderInputPortFor(node:any,nodeLabel:string){
    return ({name,kind,role,disabled,title}:{name:string;kind:string;role:'data'|'param';disabled?:boolean;title?:string})=>{
      const connected=graph.edges.some((e:any)=>e.target===node.id&&e.target_port===name);
      const compat=isInputCompatible(node,{name,kind,role});
      const aria=role==='param'?'连接参数到 '+nodeLabel+' '+name:'连接到 '+nodeLabel+' '+name;
      const fieldMeta=role==='param'?toolParameterFields(tools.get(node.tool_id)).find(f=>f.key===name):null;
      return <button
        ref={registerPortRef(node.id,name)}
        type="button"
        data-node={node.id}
        data-port={name}
        data-kind={kind}
        data-port-role={role}
        data-compatible={compat}
        disabled={disabled}
        className={'gs-model-port gs-model-input-port'+(role==='param'?' gs-model-param-port':'')+(connected?' connected':'')}
        aria-label={aria}
        title={title}
        onClick={e=>{
          e.stopPropagation();
          if(Date.now()-lastLinked.current<250)return;
          if(armed)onConnect(armed,node.id,name);
          else onError('先点击或拖动上游节点右侧的输出端口');
        }}
        onMouseDown={e=>{if(e.button===0)e.preventDefault();}}
        onPointerDown={e=>{
          if(disabled)return;
          startPortDrag(e,{direction:'from-input',nodeId:node.id,port:name,kind,role,fieldLabel:fieldMeta?.label});
        }}
        onPointerMove={movePortDrag}
        onPointerUp={finishPortDrag}
        onPointerCancel={cancelPortDrag}
        onLostPointerCapture={cancelPortDrag}
      >○</button>;
    };
  }

  const edgeKind=(edge:any)=>{
    const source=byId.get(edge.source);
    return outputKind(source)||'any';
  };

  const previewPath=useMemo(()=>{
    if(!preview)return null;
    const anchorNode=byId.get(preview.nodeId);
    if(!anchorNode)return null;
    if(preview.direction==='from-output'){
      return wireGeometry(point(anchorNode,undefined,true),{x:preview.x,y:preview.y}).d;
    }
    return wireGeometry({x:preview.x,y:preview.y},point(anchorNode,preview.port,false)).d;
  },[preview,byId,point]);

  const contextNode=contextMenu?byId.get(contextMenu.nodeId):null;
  const isDragging=Boolean(isPanning||preview||movingNodes||movingGroup||movingNote||marquee);

  let gridStep=20*camera.zoom;
  while(gridStep<10)gridStep*=2;
  while(gridStep>80)gridStep/=2;

  const stage=stageSize();
  const viewLeft=-camera.x/camera.zoom;
  const viewTop=-camera.y/camera.zoom;
  const viewW=stage.width/camera.zoom;
  const viewH=stage.height/camera.zoom;
  const mmMinX=Math.min(0,viewLeft)-80;
  const mmMinY=Math.min(0,viewTop)-80;
  const mmMaxX=Math.max(canvasBounds.width,viewLeft+viewW)+80;
  const mmMaxY=Math.max(canvasBounds.height,viewTop+viewH)+80;
  const mmW=Math.max(1,mmMaxX-mmMinX);
  const mmH=Math.max(1,mmMaxY-mmMinY);

  return <div
    ref={viewport}
    className={'gs-model-viewport'+(isDragging?' gs-dragging':'')}
    onMouseDown={e=>{
      if(e.button!==0)return;
      if((e.target as HTMLElement).closest?.('button,a,input,textarea,select,[contenteditable=true]'))return;
      e.preventDefault();
      clearTextSelection();
    }}
  >
    <div
      ref={scroll}
      className={'gs-model-scroll'+(isResetting?' gs-resetting':'')}
      aria-label="模型连接画板"
      tabIndex={0}
      style={{
        backgroundPosition:`${camera.x}px ${camera.y}px`,
        backgroundSize:`${gridStep}px ${gridStep}px`,
      }}
      onDragOver={e=>{
        if(e.dataTransfer.types.includes('application/x-geospace-tool')||e.dataTransfer.types.includes('application/x-geospace-layer')){
          e.preventDefault();
          e.dataTransfer.dropEffect='copy';
        }
      }}
      onDrop={e=>{
        const toolId=e.dataTransfer.getData('application/x-geospace-tool');
        const layerId=e.dataTransfer.getData('application/x-geospace-layer');
        if(!toolId&&!layerId)return;
        e.preventDefault();
        const pos=screenToCanvas(e.clientX,e.clientY,true);
        const snapped={x:clamp(snapCoord(pos.x,snapToGrid),0,20000),y:clamp(snapCoord(pos.y,snapToGrid),0,20000)};
        if(toolId){
          const qgis=tools.get('qgis.run');
          const tool=toolId.startsWith('native:')&&qgis?.contracts?.[toolId]?.supported?{...qgis,processing:toolId}:toolId==='qgis.run'?null:tools.get(toolId);
          if(tool)onSpawnFromMenu({kind:'tool',tool,position:snapped});
        }else if(layerId){
          const layer=layers.find((l:any)=>l.id===layerId);
          if(layer)onSpawnFromMenu({kind:'input',layer_id:layer.id,label:layer.name,position:snapped});
        }
      }}
      onKeyDown={event=>{
        const target=event.target as HTMLElement;
        if(target.closest?.('input,textarea,select,[contenteditable=true]'))return;
        if(event.key===' '){event.preventDefault();space.current=true;}
        if((event.key==='0'||event.key==='Home')&&!event.ctrlKey&&!event.metaKey&&!event.altKey){
          event.preventDefault();
          resetView();
          return;
        }
        if((event.key==='A'||event.key==='a')&&event.shiftKey&&!event.ctrlKey&&!event.metaKey){
          event.preventDefault();
          viewportRef?.current?.openSearchAtCenter();
          return;
        }
        if(['Delete','Backspace'].includes(event.key)){
          if(removable){event.preventDefault();removeSelectedEdge();return;}
          if(selectedSet.size){event.preventDefault();onRemoveNodes([...selectedSet]);return;}
        }
      }}
      onKeyUp={event=>{if(event.key===' ')space.current=false;}}
      onBlur={()=>{space.current=false;}}
      onMouseDown={e=>{
        if(e.button!==0||isInteractiveSurface(e.target as HTMLElement))return;
        e.preventDefault();
        clearTextSelection();
        scroll.current?.focus({preventScroll:true});
      }}
      onPointerDown={e=>{
        if(isInteractiveSurface(e.target as HTMLElement))return;
        setSearchMenu(null);setContextMenu(null);
        if(e.button!==0)return;
        clearTextSelection();
        cancelResetTransition();
        const view=scroll.current;
        if(!view)return;
        if(e.shiftKey){
          const start=screenToCanvas(e.clientX,e.clientY);
          marqueeRef.current={pointer:e.pointerId,start,rect:null};
          view.setPointerCapture?.(e.pointerId);
          e.preventDefault();
        }else{
          pan.current={pointer:e.pointerId,x:e.clientX,y:e.clientY,camX:cameraRef.current.x,camY:cameraRef.current.y,moved:false,captured:false};
        }
      }}
      onClick={e=>{
        if(isInteractiveSurface(e.target as HTMLElement))return;
        if(Date.now()-lastPanned.current<200)return;
        onSelect(null);onArm(null);setEdgeId(null);setFocusedNoteId(null);setSearchMenu(null);setContextMenu(null);
      }}
      onDoubleClick={event=>{
        if(isInteractiveSurface(event.target as HTMLElement))return;
        openSearchAt(event.clientX,event.clientY);
      }}
      onContextMenu={e=>{
        if(isInteractiveSurface(e.target as HTMLElement))return;
        e.preventDefault();
        openSearchAt(e.clientX,e.clientY);
      }}
      onPointerDownCapture={event=>{
        if(event.button!==1&&!(event.button===0&&space.current))return;
        event.preventDefault();event.stopPropagation();
        clearTextSelection();
        cancelResetTransition();
        const view=event.currentTarget;
        pan.current={pointer:event.pointerId,x:event.clientX,y:event.clientY,camX:cameraRef.current.x,camY:cameraRef.current.y,moved:false,captured:true};
        setIsPanning(true);
        view.setPointerCapture?.(event.pointerId);
      }}
      onPointerMove={event=>{
        const start=pan.current;
        if(start?.pointer===event.pointerId){
          if(!start.moved&&Math.hypot(event.clientX-start.x,event.clientY-start.y)>4){
            start.moved=true;
            clearTextSelection();
            cancelResetTransition();
            setIsPanning(true);
            if(!start.captured){start.captured=true;event.currentTarget.setPointerCapture?.(event.pointerId);}
          }
          if(start.moved){
            const nextCamera={
              ...cameraRef.current,
              x:start.camX+(event.clientX-start.x),
              y:start.camY+(event.clientY-start.y),
            };
            cameraRef.current=nextCamera;
            setCamera(nextCamera);
          }
        }
        const m=marqueeRef.current;
        if(m?.pointer===event.pointerId){
          const cur=screenToCanvas(event.clientX,event.clientY);
          const rect={x:Math.min(m.start.x,cur.x),y:Math.min(m.start.y,cur.y),width:Math.abs(cur.x-m.start.x),height:Math.abs(cur.y-m.start.y)};
          m.rect=rect;
          setMarquee(rect);
        }
      }}
      onPointerUp={event=>{
        if(pan.current?.pointer===event.pointerId){
          if(pan.current.moved)lastPanned.current=Date.now();
          pan.current=null;
          setIsPanning(false);
          if(event.currentTarget.hasPointerCapture?.(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
        }
        const m=marqueeRef.current;
        if(m?.pointer===event.pointerId){
          marqueeRef.current=null;
          setMarquee(null);
          if(m.rect&&m.rect.width>8&&m.rect.height>8){
            const hitIds=graph.nodes.filter((n:any)=>{
              const box=sizeOf(n);
              return n.position.x+box.width>=m.rect.x&&n.position.x<=m.rect.x+m.rect.width&&n.position.y+box.height>=m.rect.y&&n.position.y<=m.rect.y+m.rect.height;
            }).map((n:any)=>n.id);
            onSelectMany(hitIds);
          }
          if(event.currentTarget.hasPointerCapture?.(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
        }
      }}
      onLostPointerCapture={()=>{pan.current=null;setIsPanning(false);marqueeRef.current=null;setMarquee(null);}}
      onPointerCancel={()=>{pan.current=null;setIsPanning(false);marqueeRef.current=null;setMarquee(null);}}
    >
      {/* Empty State Onboarding */}
      {!graph.nodes.length&&!notes.length&&!groups.length&&<div className="gs-model-empty">
        <h3>ComfyUI 风格地理处理工作流</h3>
        <p>① 从左侧直接拖入工程图层或工具　② 在节点卡片上直接修改参数　③ 拖出端口到空白处快速连接下一步</p>
        <p>滚轮无极缩放、按住画布自由拖拽平移、双击或右键添加节点；右下角「回正」居中复位。</p>
      </div>}

      <div
        ref={canvas}
        className={'gs-model-canvas'+(isResetting?' gs-resetting':'')}
        style={{transform:`translate3d(${camera.x}px, ${camera.y}px, 0) scale(${camera.zoom})`}}
      >
          {/* Persistent Group Frames */}
          {groups.map((group:any)=>{
            const live=movingGroup?.id===group.id?movingGroup:group;
            return <div
              key={group.id}
              className={'gs-model-group gs-tone-'+(group.color||'slate')}
              style={{left:live.position.x,top:live.position.y,width:live.size.width,height:live.size.height}}
              onPointerDown={e=>e.stopPropagation()}
            >
              <div
                className="gs-model-group-head"
                onPointerDown={e=>startGroupMove(e,group,'move')}
                onPointerMove={moveGroupDrag}
                onPointerUp={finishGroupDrag}
                onPointerCancel={()=>{groupDrag.current=null;setMovingGroup(null);setMovingNodes(null);}}
              >
                <input
                  aria-label={'分组标题 '+group.title}
                  className="gs-model-group-title"
                  value={group.title}
                  maxLength={120}
                  onPointerDown={e=>e.stopPropagation()}
                  onChange={e=>onUpdateGroup(group.id,{title:e.target.value},null,{coalesce:'group:'+group.id})}
                />
                <div className="gs-model-group-actions" onPointerDown={e=>e.stopPropagation()}>
                  {GROUP_COLORS.map(c=><button
                    key={c.id}
                    type="button"
                    className={'gs-model-swatch gs-tone-'+c.id+(group.color===c.id?' active':'')}
                    title={c.label}
                    aria-label={'分组颜色 '+c.label}
                    onClick={()=>onUpdateGroup(group.id,{color:c.id})}
                  />)}
                  <button type="button" className="gs-model-mini-btn" aria-label={'删除分组 '+group.title} onClick={()=>onRemoveGroup(group.id)}>×</button>
                </div>
              </div>
              <div
                className="gs-model-resize-handle"
                title="拖动调整分组大小"
                onPointerDown={e=>startGroupMove(e,group,'resize')}
                onPointerMove={moveGroupDrag}
                onPointerUp={finishGroupDrag}
                onPointerCancel={()=>{groupDrag.current=null;setMovingGroup(null);}}
              />
            </div>;
          })}

          {/* Typed SVG Bezier Edges */}
          <svg className="gs-model-edges" width={canvasBounds.width} height={canvasBounds.height} aria-label="模型连接">
            {graph.edges.map((edge:any)=>{
              const source=byId.get(edge.source),target=byId.get(edge.target);
              if(!source||!target)return null;
              const fromPt=point(source,undefined,true);
              const toPt=point(target,edge.target_port,false);
              const {d,mid}=wireGeometry(fromPt,toPt);
              const kind=edgeKind(edge);
              const isSelected=edgeId===edge.id;
              const targetRunning=rawStepStatuses[target.id]==='running';
              const sourceDone=rawStepStatuses[source.id]==='succeeded';
              return <g key={edge.id} className="gs-model-wire-group">
                <path
                  d={d}
                  data-kind={kind}
                  className={'gs-model-wire'+(isSelected?' selected':'')+(targetRunning?' flowing':'')+(sourceDone?' done':'')+(source.kind==='param'?' param-wire':'')}
                />
                <path
                  d={d}
                  className="gs-model-wire-hit"
                  role="button"
                  tabIndex={0}
                  aria-pressed={isSelected}
                  aria-label={'选中连接 '+label(source)+' → '+label(target)+' '+edge.target_port}
                  onClick={e=>{e.stopPropagation();setEdgeId(edge.id);}}
                  onDoubleClick={e=>{e.stopPropagation();onRemoveEdge(edge.id);if(isSelected)setEdgeId(null);}}
                  onKeyDown={event=>{
                    if(['Enter',' '].includes(event.key)){event.preventDefault();setEdgeId(edge.id);}
                    if(['Delete','Backspace'].includes(event.key)&&isSelected){event.preventDefault();removeSelectedEdge();}
                  }}
                />
                {isSelected&&<g className="gs-model-wire-delete" transform={`translate(${mid.x},${mid.y})`} onClick={e=>{e.stopPropagation();removeSelectedEdge();}}>
                  <circle r="9"/>
                  <text textAnchor="middle" dy="3.5">×</text>
                </g>}
              </g>;
            })}
            {previewPath&&<path d={previewPath} data-kind={preview?.kind||'any'} className="gs-model-wire gs-model-wire-preview"/>}
          </svg>

          {/* Persistent Sticky Notes */}
          {notes.map((note:any)=>{
            const live=movingNote?.id===note.id?movingNote:note;
            const isBack=sentBackNotes.has(note.id);
            const isFocused=focusedNoteId===note.id;
            return <div
              key={note.id}
              className={'gs-model-note gs-tone-'+(note.color||'amber')+(isFocused?' focused':'')+(isBack?' sent-back':'')}
              style={{left:live.position.x,top:live.position.y,width:live.size.width,height:live.size.height}}
              onPointerDown={e=>{e.stopPropagation();setFocusedNoteId(note.id);}}
            >
              <div
                className="gs-model-note-head"
                onPointerDown={e=>{setFocusedNoteId(note.id);startNoteDrag(e,note,'move');}}
                onPointerMove={moveNoteDrag}
                onPointerUp={finishNoteDrag}
                onPointerCancel={()=>{noteDrag.current=null;setMovingNote(null);}}
              >
                <input
                  aria-label={'备注标题 '+note.title}
                  className="gs-model-note-title"
                  value={note.title}
                  maxLength={120}
                  onPointerDown={e=>{e.stopPropagation();setFocusedNoteId(note.id);}}
                  onChange={e=>onUpdateNote(note.id,{title:e.target.value},{coalesce:'note-title:'+note.id})}
                />
                <button
                  type="button"
                  className="gs-model-mini-btn"
                  aria-label={(isBack?'置顶备注 ':'置底备注 ')+note.title}
                  title={isBack?'置顶显示在节点上方':'置底显示在节点下方'}
                  onPointerDown={e=>e.stopPropagation()}
                  onClick={e=>{
                    e.stopPropagation();
                    setSentBackNotes(prev=>{
                      const next=new Set(prev);
                      if(next.has(note.id))next.delete(note.id);
                      else{next.add(note.id);if(focusedNoteId===note.id)setFocusedNoteId(null);}
                      return next;
                    });
                  }}
                >{isBack?'⬆':'⬇'}</button>
                <button type="button" className="gs-model-mini-btn" aria-label={'删除备注 '+note.title} onPointerDown={e=>e.stopPropagation()} onClick={()=>onRemoveNote(note.id)}>×</button>
              </div>
              <textarea
                aria-label={'备注内容 '+note.title}
                className="gs-model-note-body"
                value={note.text}
                maxLength={2000}
                placeholder="在此记录模型说明、数据来源或参数依据…"
                onPointerDown={e=>e.stopPropagation()}
                onChange={e=>onUpdateNote(note.id,{text:e.target.value},{coalesce:'note-text:'+note.id})}
              />
              <div
                className="gs-model-resize-handle"
                title="拖动调整备注大小"
                onPointerDown={e=>startNoteDrag(e,note,'resize')}
                onPointerMove={moveNoteDrag}
                onPointerUp={finishNoteDrag}
                onPointerCancel={()=>{noteDrag.current=null;setMovingNote(null);}}
              />
            </div>;
          })}

          {/* ComfyUI Interactive Graph Nodes */}
          {graph.nodes.map((node:any)=>{
            const nodeLabel=label(node);
            const tool=tools.get(node.tool_id);
            const box=sizeOf(node);
            const where=positionOf(node);
            const outKind=outputKind(node);
            const isSelected=selectedSet.has(node.id);
            const stepRaw=rawStepStatuses[node.id];
            const nodeHasIssue=issues.some((i:any)=>i.node_id===node.id);
            const catTone=node.kind==='tool'?toolCategoryTone(node.tool_id):node.kind==='input'?(outKind||'vector'):node.kind;
            const outEdge=graph.edges.some((e:any)=>e.source===node.id);
            const outCompat=isOutputCompatible(node);
            const inOutputEdge=node.kind==='output'?graph.edges.find((e:any)=>e.target===node.id&&e.target_port==='source'):null;
            const upstreamForOutput=inOutputEdge?byId.get(inOutputEdge.source):null;

            return <article
              key={node.id}
              ref={el=>{if(el)nodeRefs.current.set(node.id,el);else nodeRefs.current.delete(node.id);}}
              className={
                'gs-model-node '+node.kind
                +' gs-cat-'+catTone
                +(isSelected?' selected':'')
                +(armed===node.id?' armed':'')
                +(node.collapsed?' collapsed':'')
                +(stepRaw?' state-'+stepRaw:'')
                +(nodeHasIssue?' has-issue':'')
              }
              style={{left:where.x,top:where.y,width:box.width}}
              onClick={e=>{e.stopPropagation();setSearchMenu(null);setContextMenu(null);if(Date.now()-lastDragged.current<200)return;onSelect(node.id,{multi:e.shiftKey});}}
              onContextMenu={e=>{
                e.preventDefault();e.stopPropagation();
                if(!selectedSet.has(node.id))onSelect(node.id);
                const vpRect=viewport.current?.getBoundingClientRect();
                setSearchMenu(null);
                setContextMenu({
                  screenX:clamp(vpRect?e.clientX-vpRect.left:40,10,Math.max(10,(vpRect?.width||600)-200)),
                  screenY:clamp(vpRect?e.clientY-vpRect.top:40,10,Math.max(10,(vpRect?.height||400)-230)),
                  nodeId:node.id,
                });
              }}
            >
              <div
                className="gs-model-node-title"
                tabIndex={0}
                aria-label={'移动节点 '+nodeLabel}
                onPointerDown={e=>startNodeDrag(e,node)}
                onPointerMove={moveNodeDrag}
                onPointerUp={finishNodeDrag}
                onPointerCancel={()=>{drag.current=null;setMovingNodes(null);}}
                onLostPointerCapture={()=>{drag.current=null;setMovingNodes(null);}}
                onKeyDown={e=>{
                  if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key))return;
                  e.preventDefault();
                  const d=e.shiftKey?40:10;
                  onMoveNodes({[node.id]:{
                    x:clamp(node.position.x+(e.key==='ArrowLeft'?-d:e.key==='ArrowRight'?d:0),0,20000),
                    y:clamp(node.position.y+(e.key==='ArrowUp'?-d:e.key==='ArrowDown'?d:0),0,20000),
                  }});
                }}
              >
                <button
                  type="button"
                  className="gs-model-collapse-btn"
                  aria-label={(node.collapsed?'展开节点 ':'折叠节点 ')+nodeLabel}
                  title={node.collapsed?'展开节点':'折叠节点'}
                  onPointerDown={e=>e.stopPropagation()}
                  onClick={e=>{e.stopPropagation();onChangeNode({...node,collapsed:!node.collapsed});}}
                >{node.collapsed?'▸':'▾'}</button>
                <span className="gs-model-node-kind-pill">
                  {node.kind==='input'?'数据':node.kind==='param'?'参数':node.kind==='output'?'输出':'处理'}
                </span>
                <strong className="gs-model-node-label" title={nodeLabel}>{nodeLabel}</strong>
                {statuses[node.id]&&<small className={'gs-model-step-badge '+(stepRaw||'')} title={statuses[node.id]}>{statuses[node.id]}</small>}
                <div className="gs-model-node-head-actions" onPointerDown={e=>e.stopPropagation()}>
                  <button
                    type="button"
                    className="gs-model-head-btn"
                    title="高级属性面板"
                    aria-label={'编辑属性 '+nodeLabel}
                    onClick={e=>{e.stopPropagation();onOpenInspector(node.id);}}
                  >⚙</button>
                  <button
                    type="button"
                    className="gs-model-head-btn"
                    title="删除节点"
                    aria-label={'删除节点 '+nodeLabel}
                    onClick={e=>{e.stopPropagation();onRemoveNodes([node.id]);}}
                  >×</button>
                </div>
              </div>

              {/* Output port socket on right edge */}
              {node.kind!=='output'&&<button
                ref={registerPortRef(node.id,'__out__')}
                type="button"
                data-output-node={node.id}
                data-kind={outKind||'any'}
                data-compatible={outCompat}
                className={'gs-model-port gs-model-output-port'+(outEdge?' connected':'')+(node.kind==='param'?' gs-model-param-port':'')}
                aria-label={'选择 '+nodeLabel+' 的输出端口'}
                title={node.kind==='param'
                  ?`共享参数输出（${PARAM_TYPE_LABELS[outKind]||outKind}）；拖到工具参数端口或空白画布`
                  :`输出端口（${DATA_KIND_LABELS[outKind]||outKind||'未知'}）；拖到下一节点或空白画布`}
                onClick={e=>{
                  e.stopPropagation();
                  if(Date.now()-lastLinked.current<250)return;
                  onArm(armed===node.id?null:node.id);
                }}
                onMouseDown={e=>{if(e.button===0)e.preventDefault();}}
                onPointerDown={e=>startPortDrag(e,{
                  direction:'from-output',
                  nodeId:node.id,
                  kind:outKind||'any',
                  role:node.kind==='param'?'param':'data',
                })}
                onPointerMove={movePortDrag}
                onPointerUp={finishPortDrag}
                onPointerCancel={cancelPortDrag}
                onLostPointerCapture={cancelPortDrag}
              >○</button>}

              {/* Collapsed summary dot on left edge */}
              {node.collapsed&&node.kind!=='input'&&node.kind!=='param'&&<span className="gs-model-collapsed-in-dot" aria-hidden="true"/>}

              {/* Expanded ComfyUI Inline Body */}
              {!node.collapsed&&node.kind==='input'&&<InputNodeBody
                node={node}
                nodeLabel={nodeLabel}
                layers={layers}
                contents={contents}
                onChangeNode={onChangeNode}
              />}
              {!node.collapsed&&node.kind==='param'&&<ParamNodeBody
                node={node}
                nodeLabel={nodeLabel}
                edges={graph.edges}
                onChangeNode={onChangeNode}
              />}
              {!node.collapsed&&node.kind==='output'&&<OutputNodeBody
                node={node}
                nodeLabel={nodeLabel}
                upstreamNode={upstreamForOutput}
                upstreamKind={upstreamForOutput?outputKind(upstreamForOutput):undefined}
                outputResult={outputsByNode[node.id]}
                renderInputPort={renderInputPortFor(node,nodeLabel)}
                onChangeNode={onChangeNode}
                onDisconnect={onDisconnect}
                onShowResult={onShowResult}
                onDownloadArtifact={onDownloadArtifact}
              />}
              {!node.collapsed&&node.kind==='tool'&&<ToolNodeBody
                node={node}
                nodeLabel={nodeLabel}
                tool={tool}
                graph={graph}
                layers={layers}
                contents={contents}
                cloudScenes={cloudScenes}
                issues={issues}
                byId={byId}
                renderInputPort={renderInputPortFor(node,nodeLabel)}
                onChangeNode={onChangeNode}
                onDisconnect={onDisconnect}
                onSpawnInputForPort={onSpawnInputForPort}
                onExtractParam={onExtractParam}
                onOpenInspector={onOpenInspector}
                onKeep={onKeep}
              />}
            </article>;
          })}

          {marquee&&<div className="gs-model-marquee" style={{left:marquee.x,top:marquee.y,width:marquee.width,height:marquee.height}}/>}
      </div>
    </div>

    {/* Floating Quick Search Menu */}
    {searchMenu&&<CanvasSearchMenu
      menu={searchMenu}
      catalog={catalog.filter((t:any)=>t.id!=="qgis.run")}
      layers={layers}
      contents={contents}
      onClose={()=>setSearchMenu(null)}
      onSpawn={onSpawnFromMenu}
    />}

    {/* Node Right-Click Context Menu */}
    {contextMenu&&contextNode&&<NodeContextMenu
      menu={contextMenu}
      node={contextNode}
      selectionCount={selectedSet.size}
      onClose={()=>setContextMenu(null)}
      onDuplicate={()=>onDuplicateNodes(selectedSet.size>1?[...selectedSet]:[contextNode.id])}
      onToggleCollapse={()=>onChangeNode({...contextNode,collapsed:!contextNode.collapsed})}
      onKeep={()=>onKeep(contextNode.id)}
      onGroupSelection={()=>onWrapGroup(selectedSet.size>1?[...selectedSet]:[contextNode.id])}
      onOpenInspector={()=>onOpenInspector(contextNode.id)}
      onDelete={()=>onRemoveNodes(selectedSet.size>1?[...selectedSet]:[contextNode.id])}
    />}

    {/* Optional Minimap */}
    {minimapOpen&&<div className="gs-model-minimap" aria-label="画布小地图">
      <svg
        viewBox={`${mmMinX} ${mmMinY} ${mmW} ${mmH}`}
        onClick={e=>{
          const rect=e.currentTarget.getBoundingClientRect();
          if(!rect.width||!rect.height)return;
          const cx=mmMinX+((e.clientX-rect.left)/rect.width)*mmW;
          const cy=mmMinY+((e.clientY-rect.top)/rect.height)*mmH;
          cancelResetTransition();
          const {width:vw,height:vh}=stageSize();
          const cur=cameraRef.current;
          const nextCamera={...cur,x:vw/2-cx*cur.zoom,y:vh/2-cy*cur.zoom};
          cameraRef.current=nextCamera;
          setCamera(nextCamera);
        }}
      >
        {groups.map((g:any)=><rect key={g.id} x={g.position.x} y={g.position.y} width={g.size.width} height={g.size.height} className={'gs-minimap-group gs-tone-'+(g.color||'slate')}/>)}
        {graph.edges.map((edge:any)=>{
          const s=byId.get(edge.source),t=byId.get(edge.target);
          if(!s||!t)return null;
          const p1=point(s,undefined,true),p2=point(t,edge.target_port,false);
          return <line key={edge.id} x1={p1.x} y1={p1.y} x2={p2.x} y2={p2.y} className="gs-minimap-edge"/>;
        })}
        {graph.nodes.map((n:any)=>{
          const box=sizeOf(n);
          return <rect key={n.id} x={n.position.x} y={n.position.y} width={box.width} height={box.height} rx={12} className={'gs-minimap-node '+n.kind+(selectedSet.has(n.id)?' selected':'')}/>;
        })}
        <rect
          x={viewLeft}
          y={viewTop}
          width={viewW}
          height={viewH}
          className="gs-minimap-view"
        />
      </svg>
    </div>}

    {/* Viewport Controls */}
    <div className="gs-model-zoom" role="group" aria-label="画布视口" onMouseDown={e=>e.stopPropagation()} onPointerDown={e=>e.stopPropagation()}>
      {removable&&<button type="button" onClick={removeSelectedEdge}>删除选中连接</button>}
      {selectedSet.size>1&&<button type="button" onClick={()=>onWrapGroup([...selectedSet])}>分组 ({selectedSet.size})</button>}
      <button type="button" aria-pressed={snapToGrid} title="吸附到 20px 网格" onClick={()=>setSnapToGrid(v=>!v)}>吸附</button>
      <button type="button" aria-pressed={minimapOpen} title="切换画布小地图" onClick={()=>setMinimapOpen(v=>!v)}>小地图</button>
      <span className="gs-model-zoom-readout" aria-label="当前画布缩放" title="滚轮或双指无极缩放，拖动画布自由平移">{Math.round(camera.zoom*100)}%</span>
      <button type="button" aria-label="回正画布" title="回正画布并居中显示全部节点 (快捷键 0)" onClick={resetView}>回正</button>
    </div>
  </div>;
}
