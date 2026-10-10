// Public DSH object layer only. A local reference never owns a Host turn or GIS task.
const creations=new WeakMap();
function createProjectSession(ctx,projectId,cwd){
 let pending=creations.get(ctx);if(!pending){pending=new Map();creations.set(ctx,pending);}
 const key=JSON.stringify([projectId,cwd]);if(pending.has(key))return pending.get(key);
 const operation=Promise.resolve().then(()=>ctx.sessions.create({cwd})).finally(()=>pending.delete(key));pending.set(key,operation);return operation;
}
export const GIS_SESSION_SOURCE='geospaceWorkbench';
export function gisSessionKey(projectId){return 'geospace-session-'+projectId;}
export function sessionWorkspaceMatches(actual,expected){
 if(typeof actual!=='string'||typeof expected!=='string')return false;
 const normalize=value=>value.replaceAll(String.fromCharCode(92),'/').replace(/\/+$/,'');
 const left=normalize(actual),right=normalize(expected),windows=/^(?:[a-z]:|\/\/)/i.test(right);
 return windows?left.toLowerCase()===right.toLowerCase():left===right;
}
export async function postGisContext(projectId,sessionId,signal,fetcher=globalThis.fetch){
 const response=await fetcher('/api/geospace/context',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({project_id:projectId,...(sessionId?{session_id:sessionId}:{})}),signal});
 const value=await response.json();if(!response.ok)throw new Error(value.error||'GIS工程上下文连接失败');return value;
}
export async function openProjectSession(ctx,{projectId,signal,storage=globalThis.localStorage,fetcher=globalThis.fetch}){
 if(typeof projectId!=='string'||!/^[A-Za-z0-9-]{1,128}$/.test(projectId))throw new Error('GIS工程标识无效');
 signal?.throwIfAborted();const workspace=await postGisContext(projectId,undefined,signal,fetcher);signal?.throwIfAborted();
 if(typeof workspace.cwd!=='string'||!workspace.cwd)throw new Error('GIS助手工作目录不可用');
 await ctx.sessions.refresh();signal?.throwIfAborted();const catalog=ctx.sessions.list.getSnapshot();
 let saved;try{saved=storage?.getItem(gisSessionKey(projectId));}catch{}
 const summary=saved&&catalog.byId?.[saved];
 const reusable=saved&&catalog.ids.includes(saved)&&summary?.origin!=='subagent'&&!summary?.archived&&sessionWorkspaceMatches(summary?.cwd,workspace.cwd);
 const id=reusable?saved:await createProjectSession(ctx,projectId,workspace.cwd);
 // Even a late completed create is remembered for its original project, avoiding orphan sessions.
 try{storage?.setItem(gisSessionKey(projectId),id);}catch{}
 signal?.throwIfAborted();const reference=ctx.sessions.retain(id,{source:GIS_SESSION_SOURCE,signal});
 try{await reference.ready;signal?.throwIfAborted();
  await postGisContext(projectId,id,signal,fetcher);signal?.throwIfAborted();
  ctx.uiConversation.binding(reference.binding).activate('chat');
  return {id,reference,projectId};
 }catch(error){reference.release();throw error;}
}
