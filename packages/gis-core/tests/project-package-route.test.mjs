import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {projectPackageRoute} from '../src/project-package-route.mjs';
import {clientFor,validateCall} from '../src/gateway.mjs';

test('project package route streams binary downloads and uploads through exact backend operations',async t=>{
  const requests=[];let finishDownload;
  const server=createServer(async(request,response)=>{
    requests.push({url:request.url,method:request.method,key:request.headers['x-geospace-request-key']});
    if(request.method==='GET'){
      response.writeHead(200,{'content-type':'application/zip','content-disposition':'attachment; filename=map.geospace.zip','set-cookie':'must-not-forward=1'});
      response.write('PK');finishDownload=()=>response.end('snapshot');return;
    }
    const chunks=[];for await(const chunk of request)chunks.push(chunk);
    requests.at(-1).bytes=Buffer.concat(chunks).toString();
    response.writeHead(201,{'content-type':'application/json'});response.end(JSON.stringify({project:{id:'restored'},reused:false}));
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));t.after(async()=>{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));});
  const route=projectPackageRoute(clientFor('http://127.0.0.1:'+server.address().port));
  assert.equal(route.requestBody,'streaming');
  const result=await route.fetch(new Request('http://dsh.test/api/geospace/project-package?project_id=p'));
  assert.equal(result.headers.get('content-type'),'application/zip');assert.equal(result.headers.get('set-cookie'),null);
  const reader=result.body.getReader();assert.equal(new TextDecoder().decode((await reader.read()).value),'PK');finishDownload();
  let remainder='';for(;;){const next=await reader.read();if(next.done)break;remainder+=new TextDecoder().decode(next.value);}assert.equal(remainder,'snapshot');
  let release;const waiting=new Promise(resolve=>release=resolve);
  const body=new ReadableStream({start(controller){controller.enqueue(new TextEncoder().encode('PK-start'));waiting.then(()=>{controller.enqueue(new TextEncoder().encode('-end'));controller.close();});}});
  const imported=route.fetch(new Request('http://dsh.test/api/geospace/project-package?name='+encodeURIComponent('新工程'),{method:'POST',headers:{'content-type':'application/zip','x-geospace-request-key':'retry-1'},body,duplex:'half'}));
  release();const response=await imported;assert.equal(response.status,201);assert.equal((await response.json()).project.id,'restored');
  assert.deepEqual(requests,[{url:'/v1/projects/p/package',method:'GET',key:undefined},{url:'/v1/project-packages/import?name='+encodeURIComponent('新工程'),method:'POST',key:'retry-1',bytes:'PK-start-end'}]);
  assert.throws(()=>validateCall({path:'/v1/projects/p/package'}),/not exposed/);
  const qgis=await route.fetch(new Request('http://dsh.test/api/geospace/project-package?project_id=p&format=qgis'));
  assert.equal(qgis.status,200);
  const arcgis=await route.fetch(new Request('http://dsh.test/api/geospace/project-package?project_id=p&format=arcgis'));
  assert.equal(arcgis.status,200);
  assert.deepEqual(requests.slice(-2).map(r=>r.url),['/v1/projects/p/package?format=qgis','/v1/projects/p/package?format=arcgis']);
});

test('invalid package references, extra paths, unsupported media and oversized uploads never reach the backend',async t=>{
  const original=globalThis.fetch;let requests=0;globalThis.fetch=async()=>{requests++;throw new Error('must not reach backend');};t.after(()=>globalThis.fetch=original);
  const route=projectPackageRoute(clientFor('http://127.0.0.1:8768'));
  for(const query of ['','project_id=p&project_id=q','project_id=p/../secret','project_id=p&format=bad','project_id=p&url=https://evil.test'])assert.equal((await route.fetch(new Request('http://dsh.test/api/geospace/project-package?'+query))).status,400);
  const post=(headers,query='')=>new Request('http://dsh.test/api/geospace/project-package'+query,{method:'POST',body:'zip',headers:{'content-type':'application/zip','x-geospace-request-key':'retry-1',...headers}});
  assert.equal((await route.fetch(post({'x-geospace-request-key':'../bad'}))).status,400);
  assert.equal((await route.fetch(post({},'?name=a&name=b'))).status,400);
  assert.equal((await route.fetch(post({'content-type':'text/plain'}))).status,415);
  assert.equal((await route.fetch(post({'content-length':String(2*1024**3+1)}))).status,413);
  assert.equal(requests,0);
});

test('only one research selector and explicit model input authorization are forwarded',async t=>{
  const seen=[];
  const server=createServer((req,res)=>{seen.push(req.url);res.writeHead(200,{'content-type':'application/zip'});res.end('zip');});
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve)); t.after(()=>server.close());
  const route=projectPackageRoute({origin:'http://127.0.0.1:'+server.address().port});
  const get=q=>route.fetch(new Request('http://dsh.test/api/geospace/project-package?project_id=p&'+q));
  for(const q of ['format=research','format=research&task_id=t&model_id=m&include_inputs=true','format=research&model_id=m','format=research&model_id=m&include_inputs=false','format=research&model_id=m&include_inputs=true&include_inputs=true','format=research&model_id=m/../bad&include_inputs=true','format=geospace&model_id=m&include_inputs=true']){
    assert.equal((await get(q)).status,400,q);
  }
  assert.equal(seen.length,0);
  assert.equal(await (await get('format=research&task_id=t')).text(),'zip');
  assert.equal(await (await get('format=research&model_id=m&include_inputs=true&model_revision=3&input_digest='+'a'.repeat(64))).text(),'zip');
  assert.deepEqual(seen,['/v1/projects/p/package?format=research&task_id=t','/v1/projects/p/package?format=research&model_id=m&include_inputs=true&model_revision=3&input_digest='+'a'.repeat(64)]);
});
