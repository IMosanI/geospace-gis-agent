import React, {useState} from 'react';
import type {Content, Project, Tool} from './api';
import {toolName} from './api';
import {catalogKey, groupToolCatalog} from './toolCatalog.mjs';
import {ToolDialog} from './ToolDialog';
import {Dock, WorkspaceMessage} from './WorkspaceViews';

export function ImageryWorkspace({entries, project, contents, selected, onImport, onAccepted, onViewTask}: {
  entries: Tool[]; project: Project; contents: Record<string,Content>; selected?: string;
  onImport: ()=>void; onAccepted: ()=>void; onViewTask: (id:string)=>void;
}) {
  const [choice, setChoice] = useState('raster.band_subset');
  const groups = groupToolCatalog(entries).find(group=>group.id==='imagery')?.sets || [];
  const tool = entries.find(entry=>catalogKey(entry)===choice) || groups[0]?.tools[0];
  const rasters = project.layers.filter(layer=>layer.resource.kind==='raster' || contents[layer.id]?.kind==='raster');
  if (!tool) return <WorkspaceMessage title="当前服务没有可用的遥感工具"/>;
  return <div className="gs-data-workspace">
    <div className="gs-source-navigation">
      <label>处理工具 <select value={catalogKey(tool)} onChange={event=>setChoice(event.target.value)}>
        {groups.map(group=><optgroup key={group.key} label={group.name}>
          {group.tools.map((entry:Tool)=><option key={catalogKey(entry)} value={catalogKey(entry)}>{toolName(entry)}</option>)}
        </optgroup>)}
      </select></label>
      <button onClick={onImport}>导入影像</button>
    </div>
    <Dock>{rasters.length ? <ToolDialog key={catalogKey(tool)} tool={tool} offset={0} project={project}
      initialLayerId={selected} contents={contents} onClose={()=>{}} onAccepted={onAccepted} onViewTask={onViewTask}/>
      : <WorkspaceMessage title="请先导入一幅栅格影像"/>}</Dock>
  </div>;
}
