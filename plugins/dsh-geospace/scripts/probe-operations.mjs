/** Reproducible real-engine outputs for independent GEOS comparison. */
import {readFile} from 'node:fs/promises';
import {executeOperations} from '../src/processing/operations.mjs';
import {executeWasm} from '../src/processing/wasm.mjs';
import {contractFor} from '../src/processing/contract.mjs';
const fixtures=JSON.parse(await readFile(new URL('../tests/fixtures/browser-operations-golden.json',import.meta.url))).cases;
const wasmBytes=await readFile(new URL('../node_modules/geolibre-wasm/geolibre-cli.wasm',import.meta.url));
const results=[];
for(const fixture of fixtures){
  const job={tool_id:fixture.tool_id,tool_version:'1.0.0',input:{source:{kind:'dataset',id:'source'},...(fixture.mask?{mask:{kind:'dataset',id:'mask'}}:{})},collections:{source:fixture.source,...(fixture.mask?{mask:fixture.mask}:{})}};
  const engine=contractFor({id:job.tool_id,version:job.tool_version});
  results.push({name:fixture.name,tool_id:job.tool_id,engine:engine.id,result:engine.id==='browser-geolibre'?await executeWasm(job,wasmBytes):executeOperations(job)});
}
process.stdout.write(JSON.stringify(results));
