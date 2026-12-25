import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {apply} from './helpers/host.mjs';
import {clientFor} from '../src/gateway.mjs';

test('authenticated download validates project layer then forwards TIFF as a stream',async()=>{
 const paths=[];let emitted=false,release;
 const server=createServer((request,response)=>{
  paths.push(request.url);
  if(request.url==='/v1/projects/p/layers/l/content'){response.setHeader('content-type','application/json');response.end(JSON.stringify({kind:'raster',download_url:'/v1/rasters/r/download.tif'}));return;}
  if(request.url==='/v1/rasters/r/download.tif'){response.setHeader('content-type','image/tiff');response.write('II*');release=()=>{emitted=true;response.end('sample');};return;}
  response.writeHead(404);response.end();
 });
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const origin='http://127.0.0.1:'+server.address().port;
 const routes=[];apply({on(){},tools:{register(){}},connection:{fetch:{register:r=>routes.push(r)}},systemPrompt:{context(){},section(){}},sessionController:{}},{backendUrl:origin});
 const route=routes.find(r=>r.path==='/api/geospace/download');
 try{
  const result=await route.fetch(new Request('http://dsh.test/api/geospace/download?project_id=p&layer_id=l'));
  assert.equal(result.status,200);assert.equal(result.headers.get('content-type'),'image/tiff');assert.equal(emitted,false);release();assert.equal(await result.text(),'II*sample');
  assert.deepEqual(paths,['/v1/projects/p/layers/l/content','/v1/rasters/r/download.tif']);
  for(const query of ['project_id=p&layer_id=l&url=https://evil.test','project_id=p&project_id=p&layer_id=l','project_id=p/../secret&layer_id=l'])assert.equal((await route.fetch(new Request('http://dsh.test/api/geospace/download?'+query))).status,400);
  assert.equal(paths.length,2);
  await assert.rejects(clientFor(origin).stream({path:'/v1/datasets/r'}),/Only raster/);
 }finally{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
});

test('bounded JSON binary gateway rejects advertised large originals before body allocation',async()=>{
 const server=createServer((_request,response)=>{response.setHeader('content-type','image/tiff');response.setHeader('content-length',40*1024*1024);response.write('small');});
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 try{await assert.rejects(clientFor('http://127.0.0.1:'+server.address().port).reply({path:'/v1/rasters/r/download.tif'}),/32MiB/);}finally{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
});

test('desktop download guards exact resource before opening immutable raster stream',async()=>{
 const paths=[];
 const expected={kind:'artifact',id:'a',version:'a'.repeat(64)};
 let resource={...expected};
 const server=createServer((request,response)=>{
  paths.push(request.url);
  if(request.url.endsWith('/content')){response.setHeader('content-type','application/json');response.end(JSON.stringify({kind:'raster',resource,download_url:'/v1/rasters/r/download.tif'}));return;}
  response.setHeader('content-type','image/tiff');response.end('II*test');
 });
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const routes=[];apply({on(){},tools:{register(){}},connection:{fetch:{register:r=>routes.push(r)}},systemPrompt:{context(){},section(){}},sessionController:{}},{backendUrl:'http://127.0.0.1:'+server.address().port});
 const route=routes.find(r=>r.path==='/api/geospace/download');
 const url='http://dsh.test/api/geospace/download?project_id=p&layer_id=l&expected_kind=artifact&expected_id=a&expected_version='+expected.version;
 try{
   let answer=await route.fetch(new Request(url));assert.equal(answer.status,200);assert.equal(await answer.text(),'II*test');
   assert.deepEqual(paths,['/v1/projects/p/layers/l/content','/v1/rasters/r/download.tif']);
   resource={...expected,version:'b'.repeat(64)};answer=await route.fetch(new Request(url));assert.equal(answer.status,409);
   delete resource.version;answer=await route.fetch(new Request(url));assert.equal(answer.status,409);
   assert.equal(paths.filter(p=>p.endsWith('download.tif')).length,1);
   assert.equal((await route.fetch(new Request(url+'&expected_id=a'))).status,400);
   assert.equal((await route.fetch(new Request(url.split('&expected_version=')[0]))).status,400);
 }finally{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
});
