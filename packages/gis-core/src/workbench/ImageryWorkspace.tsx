import React, {useState} from 'react';
import type {Content, Project, Tool} from './api';
import {toolName} from './api';
import {catalogKey, groupToolCatalog} from './toolCatalog.mjs';
import {ToolDialog} from './ToolDialog';
import {Dock, WorkspaceMessage} from './WorkspaceViews';

export function ImageryWorkspace({entries, project, contents, selected, onImport, onAccepted, onViewTask, onOpenCloud, geeEnabled = false, stacEnabled = false}: {
  entries: Tool[]; project: Project; contents: Record<string,Content>; selected?: string;
  onImport: ()=>void; onAccepted: ()=>void; onViewTask: (id:string)=>void;
  onOpenCloud?: (source: 'gee' | 'stac') => void; geeEnabled?: boolean; stacEnabled?: boolean;
}) {
  const [choice, setChoice] = useState('raster.band_subset');
  const groups = groupToolCatalog(entries).find(group=>group.id==='imagery')?.sets || [];
  const tool = entries.find(entry=>catalogKey(entry)===choice) || groups[0]?.tools[0];
  const rasters = project.layers.filter(layer=>layer.resource.kind==='raster' || contents[layer.id]?.kind==='raster');
  if (!tool) return <WorkspaceMessage title="当前服务没有可用的遥感工具"/>;
  return <div className="gs-data-workspace gs-imagery-workspace">
    <div className="gs-source-navigation gs-imagery-bar">
      <label className="gs-imagery-picker"><span>处理工具</span><select value={catalogKey(tool)} onChange={event=>setChoice(event.target.value)}>
        {groups.map(group=><optgroup key={group.key} label={group.name}>
          {group.tools.map((entry:Tool)=><option key={catalogKey(entry)} value={catalogKey(entry)}>{toolName(entry)}</option>)}
        </optgroup>)}
      </select></label>
      <button className="gs-primary" onClick={onImport}>导入影像</button>
      {onOpenCloud && geeEnabled && <button type="button" onClick={()=>onOpenCloud('gee')}>从 Earth Engine 获取</button>}
      {onOpenCloud && stacEnabled && <button type="button" onClick={()=>onOpenCloud('stac')}>从 STAC 获取</button>}
    </div>
    <Dock>{rasters.length ? <ToolDialog key={catalogKey(tool)} tool={tool} offset={0} project={project}
      initialLayerId={selected} contents={contents} onClose={()=>{}} onAccepted={onAccepted} onViewTask={onViewTask}/>
      : <WorkspaceMessage title="请先导入一幅栅格影像" hint="支持本地 GeoTIFF 与多波段遥感影像，或从 Earth Engine / STAC 遥感目录检索云端影像；导入后可进行光谱指数计算、波段合成、主成分变换与非监督分类。">
        <div className="gs-imagery-empty-actions">
          <button className="gs-primary" onClick={onImport}>＋ 导入栅格影像</button>
          {onOpenCloud && geeEnabled && <button type="button" onClick={()=>onOpenCloud('gee')}>从 Earth Engine 获取</button>}
          {onOpenCloud && stacEnabled && <button type="button" onClick={()=>onOpenCloud('stac')}>从 STAC 获取</button>}
        </div>
      </WorkspaceMessage>}</Dock>
  </div>;
}
