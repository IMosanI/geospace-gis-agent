import test from 'node:test';import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRasterSnapshotLoader,prepareRasterJob,browserRasterSourceError,rasterParameterError} from '../src/processing/raster-job.mjs';
const s=JSON.parse(readFileSync(new URL('./fixtures/browser-raster-golden.json',import.meta.url))).cases[0].snapshot;
const tool={id:s.tool_id,version:s.tool_version},project={id:'project',layers:[{id:s.source.layer_id,resource:s.source.resource}]},contents={[s.source.layer_id]:{kind:'raster',descriptor:{...s.grid,count:2}}};
const job=()=>prepareRasterJob(tool,s.input,project,contents,' result ','receipt');
test('verified snapshot is reusable without a service request for the same input version and accepts reordered JSON properties',async()=>{
 let calls=0;const loader=createRasterSnapshotLoader(async()=>{calls++;return {...s,source:{resource:s.source.resource,layer_id:s.source.layer_id}};});
 const a=job();await loader(a);a.publication.request.output_name='new name';a.publication.request.request_key='new receipt';await loader(a);assert.equal(calls,1);
 a.publication.sources.source.resource={...s.source.resource,version:'changed'};await assert.rejects(loader(a),/版本/);assert.equal(calls,2);
});
test('aborted or failed snapshot loads are not cached, retry uses the service again',async()=>{
 let calls=0,abort=new AbortController();const loader=createRasterSnapshotLoader(async()=>{calls++;if(calls===1){abort.abort();return s;}if(calls===2)throw Error('offline');return s;});
 await assert.rejects(loader(job(),abort.signal),{name:'AbortError'});await assert.rejects(loader(job()),/offline/);await loader(job());await loader(job());assert.equal(calls,3);
});
test('browser grid budget and actual source band count are checked before any fetch',()=>{
 assert.equal(browserRasterSourceError(contents[s.source.layer_id].descriptor),'');
 assert.match(browserRasterSourceError({...s.grid,width:1024,height:1024}),/裁剪/);
 assert.match(browserRasterSourceError({...s.grid,transform:[1,1,0,0,-1,0]}),/北向/);
 assert.match(rasterParameterError(tool,{band_a:1,band_b:1},{count:2}),/不同/);
 assert.match(rasterParameterError(tool,{band_a:1,band_b:3},{count:2}),/波段数/);
 assert.match(rasterParameterError({id:'insar.normalize'},{quantity:'velocity',unit:'mm'}),/每年/);
 const a=job();assert.equal(a.publication.request.output_name,'result');assert.equal(a.publication.request.implementation_id,'browser-raster');
});
