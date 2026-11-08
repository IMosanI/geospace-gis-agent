import {api} from '../src/workbench/api.ts';
import type {Project,Task,Ref,Tool} from '../src/workbench/api.ts';

async function stableResponses(){
  const project:Project=await api('GET','/v1/projects/example');
  const task:Task=await api('GET','/v1/projects/example/tasks/task');
  const tasks:Task[]=(await api('GET','/v1/projects/example/tasks')).tasks;
  const tools:Tool[]=(await api('GET','/v1/tools')).tools;
  const ref:Ref={kind:'raster',id:'id',version:'version'};
  // @ts-expect-error Status is constrained by the service model.
  task.status='completed';
  // @ts-expect-error Map centers must contain exactly longitude and latitude.
  project.view.center=[1,2,3];
  // @ts-expect-error Resource kinds must be part of the protocol.
  ref.kind='filesystem';
  // @ts-expect-error Project responses have no task status.
  const wrong:string=(await api('GET','/v1/projects/example')).status;
  return {project,task,tasks,tools,ref};
}
void stableResponses;
