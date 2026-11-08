import {defineTool} from '@deepseek-ai/dsh-tools';
import {registerAssistant as register} from '@geospace/gis-core/agent';
import pkg from '../package.json' with {type:'json'};
export const inject=['tools','connection','systemPrompt','sessionController'];
export function registerAssistant(ctx,config,api){return register(ctx,{...config,clientVersion:pkg.version},api,{defineTool});}
