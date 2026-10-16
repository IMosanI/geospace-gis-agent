// Compose the two public registrations for focused contract tests. Native
// Cordis mounting, unloading and synchronization have separate integration tests.
import {registerCore} from '../../src/host.mjs';
import {registerAssistant} from '../../src/assistant-host.mjs';
import {clientFor} from '../../src/gateway.mjs';
export function apply(ctx,config={}){
  const api=clientFor(config.backendUrl);
  registerCore(ctx,api);
  registerAssistant(ctx,config,api);
}
