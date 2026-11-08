import {defineTool} from '@deepseek-ai/dsh-tools';
import {registerAssistant as register} from '../../src/assistant-host.mjs';
export function registerAssistant(ctx,config,api){return register(ctx,config,api,{defineTool});}
