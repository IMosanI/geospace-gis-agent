import {executeWasm} from './wasm.mjs';
self.onmessage=async({data})=>{
  try{self.postMessage({result:await executeWasm(data.job,data.wasmBytes)});}
  catch(error){self.postMessage({error:error instanceof Error?error.message:'WASM 计算失败'});}
};
