import {components} from '@geospace/gis-core/server';
const assistantInject=['tools','connection','systemPrompt','sessionController'];

export function component(id){
  const definition=components.find(value=>value.id===id);
  if(!definition)throw new Error('Unknown GIS component');
  return {
    inject:['geospaceExtensions',...(id==='assistant'?assistantInject:[])],
    meta:{title:definition.name,description:definition.description},
    apply(ctx){
      const core=ctx.geospaceExtensions;
      ctx.effect(()=>core.extensions.activateMany(definition.capabilities),'geospace component: '+id);
      if(id==='assistant')core.registerAssistant(ctx);
    }
  };
}
