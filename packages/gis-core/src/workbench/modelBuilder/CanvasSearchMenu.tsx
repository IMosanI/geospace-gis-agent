import React,{useEffect,useMemo,useRef,useState} from 'react';
import {DATA_KIND_LABELS,PARAM_TYPE_LABELS,paramTypeCompatible,toolParameterFields} from './referencePorts.mjs';

export type SearchMenuState = {
  screenX: number;
  screenY: number;
  canvasX: number;
  canvasY: number;
  wire?: {
    direction: 'from-output' | 'from-input';
    nodeId: string;
    port?: string;
    kind: string;
    role: 'data' | 'param';
    fieldLabel?: string;
  };
};

export type NodeContextState = {
  screenX: number;
  screenY: number;
  nodeId: string;
};

type Entry = {
  id: string;
  section: string;
  title: string;
  subtitle?: string;
  badge?: string;
  kindTone?: string;
  action: () => void;
};

export function CanvasSearchMenu({
  menu,
  catalog,
  layers,
  contents,
  onClose,
  onSpawn,
}: {
  menu: SearchMenuState;
  catalog: any[];
  layers: any[];
  contents: Record<string, any>;
  onClose: () => void;
  onSpawn: (payload: any) => void;
}) {
  const [query,setQuery]=useState('');
  const [activeIndex,setActiveIndex]=useState(0);
  const inputRef=useRef<HTMLInputElement>(null);

  useEffect(()=>{inputRef.current?.focus();},[]);

  const entries = useMemo<Entry[]>(()=>{
    const wire=menu.wire;
    const items:Entry[]=[];
    const pos={x:menu.canvasX,y:menu.canvasY};

    if(!wire){
      items.push(
        {id:'basic:input',section:'基础节点',title:'输入图层节点',subtitle:'绑定本工程矢量或栅格图层',badge:'数据',kindTone:'vector',action:()=>onSpawn({kind:'input',position:pos})},
        {id:'basic:param-num',section:'基础节点',title:'共享参数（数值）',subtitle:'一个数值同时连接到多个工具参数',badge:'数值',kindTone:'number',action:()=>onSpawn({kind:'param',value_type:'number',value:0,label:'共享数值',position:pos})},
        {id:'basic:param-int',section:'基础节点',title:'共享参数（整数）',subtitle:'共享波段号、窗口大小、分级数等',badge:'整数',kindTone:'integer',action:()=>onSpawn({kind:'param',value_type:'integer',value:1,label:'共享整数',position:pos})},
        {id:'basic:param-str',section:'基础节点',title:'共享参数（文本）',subtitle:'共享字段名、表达式或目标坐标系',badge:'文本',kindTone:'string',action:()=>onSpawn({kind:'param',value_type:'string',value:'',label:'共享文本',position:pos})},
        {id:'basic:param-bool',section:'基础节点',title:'共享参数（布尔）',subtitle:'统一控制多个开关参数',badge:'布尔',kindTone:'boolean',action:()=>onSpawn({kind:'param',value_type:'boolean',value:true,label:'共享开关',position:pos})},
        {id:'basic:output',section:'基础节点',title:'输出成果节点',subtitle:'将上游成果加入地图或保存为文件',badge:'输出',kindTone:'document',action:()=>onSpawn({kind:'output',position:pos})},
        {id:'basic:group',section:'画布组织',title:'新建分组框',subtitle:'将一组分析步骤归类并联动拖拽',badge:'分组',action:()=>onSpawn({kind:'group',position:pos})},
        {id:'basic:note',section:'画布组织',title:'新建画布备注',subtitle:'记录参数说明、数据来源与模型注释',badge:'备注',action:()=>onSpawn({kind:'note',position:pos})},
      );
      for(const layer of layers){
        const kind=contents[layer.id]?.kind;
        if(!['vector','raster'].includes(kind))continue;
        items.push({
          id:'layer:'+layer.id,
          section:'工程图层',
          title:layer.name,
          subtitle:'创建已绑定的输入图层节点',
          badge:DATA_KIND_LABELS[kind]||kind,
          kindTone:kind,
          action:()=>onSpawn({kind:'input',layer_id:layer.id,label:layer.name,position:pos}),
        });
      }
      for(const tool of catalog){
        items.push({
          id:'tool:'+tool.id,
          section:'处理工具',
          title:tool.name||tool.id,
          subtitle:tool.id,
          badge:DATA_KIND_LABELS[tool.output_type]||tool.output_type,
          kindTone:tool.output_type,
          action:()=>onSpawn({kind:'tool',tool,position:pos}),
        });
      }
    }else if(wire.direction==='from-output'){
      if(wire.role==='param'){
        const valueType=wire.kind;
        for(const tool of catalog){
          const compatibleField=toolParameterFields(tool).find(f=>f.paramKind&&paramTypeCompatible(valueType,f.paramKind));
          if(!compatibleField)continue;
          items.push({
            id:'tool:'+tool.id+':'+compatibleField.key,
            section:'兼容的处理工具',
            title:tool.name||tool.id,
            subtitle:`将自动连入参数「${compatibleField.label}」`,
            badge:PARAM_TYPE_LABELS[valueType]||valueType,
            kindTone:valueType,
            action:()=>onSpawn({kind:'tool',tool,position:pos,autoConnect:{source:wire.nodeId,targetPort:compatibleField.key}}),
          });
        }
      }else{
        items.push({
          id:'basic:output',
          section:'输出成果',
          title:'输出成果节点',
          subtitle:'直接发布此节点成果',
          badge:'输出',
          kindTone:'document',
          action:()=>onSpawn({kind:'output',position:pos,autoConnect:{source:wire.nodeId,targetPort:'source'}}),
        });
        for(const tool of catalog){
          const matchingPort=(tool.ports||[]).find((p:any)=>p.kind===wire.kind);
          if(!matchingPort)continue;
          items.push({
            id:'tool:'+tool.id,
            section:'兼容的下游工具',
            title:tool.name||tool.id,
            subtitle:`${tool.id} · 自动连入 ${matchingPort.name}`,
            badge:DATA_KIND_LABELS[tool.output_type]||tool.output_type,
            kindTone:tool.output_type,
            action:()=>onSpawn({kind:'tool',tool,position:pos,autoConnect:{source:wire.nodeId,targetPort:matchingPort.name}}),
          });
        }
      }
    }else if(wire.direction==='from-input'){
      if(wire.role==='param'){
        const paramTypes=wire.kind==='any_scalar'?['number','integer','string','boolean']:wire.kind==='number'?['number','integer']:[wire.kind];
        for(const vt of paramTypes){
          items.push({
            id:'param:'+vt,
            section:'创建共享参数并连接',
            title:`共享参数（${PARAM_TYPE_LABELS[vt]||vt}）`,
            subtitle:`连接到「${wire.fieldLabel||wire.port}」`,
            badge:PARAM_TYPE_LABELS[vt]||vt,
            kindTone:vt,
            action:()=>onSpawn({kind:'param',value_type:vt,label:wire.fieldLabel||'共享参数',position:pos,autoConnect:{target:wire.nodeId,targetPort:wire.port}}),
          });
        }
      }else{
        for(const layer of layers){
          const kind=contents[layer.id]?.kind;
          if(wire.kind!=='any'&&kind!==wire.kind)continue;
          if(!['vector','raster'].includes(kind))continue;
          items.push({
            id:'layer:'+layer.id,
            section:'工程图层',
            title:layer.name,
            subtitle:'创建输入节点并自动连接',
            badge:DATA_KIND_LABELS[kind]||kind,
            kindTone:kind,
            action:()=>onSpawn({kind:'input',layer_id:layer.id,label:layer.name,position:pos,autoConnect:{target:wire.nodeId,targetPort:wire.port}}),
          });
        }
        items.push({
          id:'basic:input',
          section:'基础节点',
          title:'空白输入图层节点',
          subtitle:'稍后选择工程图层',
          badge:'数据',
          kindTone:wire.kind==='raster'?'raster':'vector',
          action:()=>onSpawn({kind:'input',position:pos,autoConnect:{target:wire.nodeId,targetPort:wire.port}}),
        });
        for(const tool of catalog){
          if(wire.kind!=='any'&&tool.output_type!==wire.kind)continue;
          items.push({
            id:'tool:'+tool.id,
            section:'兼容的上游工具',
            title:tool.name||tool.id,
            subtitle:tool.id,
            badge:DATA_KIND_LABELS[tool.output_type]||tool.output_type,
            kindTone:tool.output_type,
            action:()=>onSpawn({kind:'tool',tool,position:pos,autoConnect:{target:wire.nodeId,targetPort:wire.port}}),
          });
        }
      }
    }

    const words=query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if(!words.length)return items.slice(0,40);
    return items.filter(item=>words.every(w=>(item.title+' '+(item.subtitle||'')+' '+item.section).toLowerCase().includes(w))).slice(0,40);
  },[menu,catalog,layers,contents,query,onSpawn]);

  useEffect(()=>{setActiveIndex(0);},[query,menu]);

  const headerText=!menu.wire
    ?'添加节点到画布'
    :menu.wire.direction==='from-output'
      ?`连向兼容下游（${DATA_KIND_LABELS[menu.wire.kind]||PARAM_TYPE_LABELS[menu.wire.kind]||menu.wire.kind}）`
      :`选择兼容上游（${DATA_KIND_LABELS[menu.wire.kind]||PARAM_TYPE_LABELS[menu.wire.kind]||menu.wire.kind}）`;

  return <div
    className="gs-model-search-menu"
    role="dialog"
    aria-label="快捷添加节点"
    style={{left:menu.screenX,top:menu.screenY}}
    onPointerDown={e=>e.stopPropagation()}
    onKeyDown={e=>{
      if(e.key==='Escape'){e.preventDefault();onClose();}
      else if(e.key==='ArrowDown'){e.preventDefault();setActiveIndex(i=>entries.length?(i+1)%entries.length:0);}
      else if(e.key==='ArrowUp'){e.preventDefault();setActiveIndex(i=>entries.length?(i-1+entries.length)%entries.length:0);}
      else if(e.key==='Enter'&&entries[activeIndex]){e.preventDefault();entries[activeIndex].action();onClose();}
    }}
  >
    <div className="gs-model-search-head">
      <strong>{headerText}</strong>
      <button type="button" className="gs-model-mini-btn" aria-label="关闭节点菜单" onClick={onClose}>×</button>
    </div>
    <input
      ref={inputRef}
      aria-label="搜索快捷节点"
      placeholder="搜索工具、图层或参数节点…"
      value={query}
      onChange={e=>setQuery(e.target.value)}
    />
    <div className="gs-model-search-list" role="listbox">
      {!entries.length&&<p className="gs-model-search-empty">没有找到兼容或匹配的节点</p>}
      {entries.map((entry,index)=><button
        key={entry.id}
        type="button"
        role="option"
        aria-selected={index===activeIndex}
        className={'gs-model-search-item'+(index===activeIndex?' active':'')}
        onMouseEnter={()=>setActiveIndex(index)}
        onClick={()=>{entry.action();onClose();}}
      >
        <span className="gs-model-search-dot" data-kind={entry.kindTone||'any'}/>
        <span className="gs-model-search-text">
          <strong>{entry.title}</strong>
          {entry.subtitle&&<small>{entry.subtitle}</small>}
        </span>
        {entry.badge&&<em className="gs-model-search-badge">{entry.badge}</em>}
      </button>)}
    </div>
  </div>;
}

export function NodeContextMenu({
  menu,
  node,
  selectionCount,
  onClose,
  onDuplicate,
  onToggleCollapse,
  onKeep,
  onGroupSelection,
  onOpenInspector,
  onDelete,
}: {
  menu: NodeContextState;
  node: any;
  selectionCount: number;
  onClose: () => void;
  onDuplicate: () => void;
  onToggleCollapse: () => void;
  onKeep: () => void;
  onGroupSelection: () => void;
  onOpenInspector: () => void;
  onDelete: () => void;
}) {
  return <div
    className="gs-model-context-menu"
    role="menu"
    aria-label="节点操作菜单"
    style={{left:menu.screenX,top:menu.screenY}}
    onPointerDown={e=>e.stopPropagation()}
  >
    <button type="button" role="menuitem" onClick={()=>{onDuplicate();onClose();}}>复制节点 {selectionCount>1?`(${selectionCount})`:''}</button>
    <button type="button" role="menuitem" onClick={()=>{onToggleCollapse();onClose();}}>{node.collapsed?'展开参数卡片':'折叠为紧凑栏'}</button>
    {node.kind!=='output'&&node.kind!=='param'&&<button type="button" role="menuitem" onClick={()=>{onKeep();onClose();}}>＋ 添加输出成果节点</button>}
    <button type="button" role="menuitem" onClick={()=>{onGroupSelection();onClose();}}>用分组框包裹{selectionCount>1?` (${selectionCount} 节点)`:''}</button>
    <button type="button" role="menuitem" onClick={()=>{onOpenInspector();onClose();}}>在高级属性栏中编辑</button>
    <hr/>
    <button type="button" role="menuitem" className="danger" onClick={()=>{onDelete();onClose();}}>删除节点{selectionCount>1?` (${selectionCount})`:''}</button>
  </div>;
}
