// Own just one namespaced Session seat; native Conversation factories own their child slots.
export function registerAssistantSlots(ctx,Panel,Assistant,Icon){
 ctx.slots.inject('main',()=>{
  const panel=ctx.slots.register({name:'main',key:'geospace',children:{'geospace.assistant':{kind:'single',scope:'session'}}},Panel);
  const assistant=ctx.slots.register({name:'geospace.assistant'},Assistant);
  return ()=>{assistant();panel();};
 });
 ctx.slots.inject('sidebar.panellist',()=>ctx.slots.register({name:'sidebar.panellist',id:'geospace',order:30,label:()=> 'GIS 工作台'},Icon));
}
