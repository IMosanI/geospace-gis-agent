import {definitions,componentService} from './native-extensions.mjs';
const assistantInject=['tools','connection','systemPrompt','sessionController'];

export function component(id){
  const definition=definitions.find(value=>value.id===id);
  if(!definition)throw new Error('Unknown GIS component');
  return {
    inject:['geospaceExtensions',...(definition.dependencies||[]).map(componentService),...(id==='assistant.gis'?assistantInject:[])],
    meta:{title:definition.name,description:definition.description},
    apply(ctx){
      const core=ctx.geospaceExtensions;
      ctx.provide(componentService(id),{});
      ctx.effect(()=>core.extensions.activate(id),'geospace component: '+id);
      if(id==='assistant.gis')core.registerAssistant(ctx);
    }
  };
}
