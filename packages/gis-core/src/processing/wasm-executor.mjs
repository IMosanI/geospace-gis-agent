import {executeInWorker} from './executor.mjs';
import {wasmContract} from './contract.mjs';
let running=false;
/** A single WASM task per page bounds concurrent native heaps. */
export async function executeWasmInWorker(source,payload,options={}){
  if(running)throw new Error('另一项 WASM 分析正在运行，完成后请重试');
  running=true;
  try{return await executeInWorker(source,payload,{timeoutMs:wasmContract.limits.timeout_ms,...options});}
  finally{running=false;}
}
