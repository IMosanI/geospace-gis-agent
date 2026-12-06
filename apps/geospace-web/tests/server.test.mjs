import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer,request} from 'node:http';
import {mkdtemp,mkdir,rm,writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {startApp} from '../src/server.mjs';

test('independent host serves GIS through bounded routes, checks origins, and persists coarse components',async()=>{
 const home=await mkdtemp(join(tmpdir(),'geospace-web-'));
 const backend=createServer((req,res)=>{res.setHeader('content-type','application/json');res.end(JSON.stringify(req.url.endsWith('/context')?{id:'one',name:'one',revision:1,layers:[]}:req.url==='/v1/projects'?[{id:'one',name:'one'}]:{}));});
 await new Promise(resolve=>backend.listen(0,'127.0.0.1',resolve));
 const options={port:0,home,backendUrl:'http://127.0.0.1:'+backend.address().port};
 let app=await startApp(options);
 try {
  const cross=await fetch(app.origin+'/api/app/components',{headers:{origin:'https://other.example'}});assert.equal(cross.status,403);
  const badHost=await new Promise(resolve=>{const req=request(app.origin+'/api/app/components',{headers:{host:'other.example'}},res=>{res.resume();res.on('end',()=>resolve(res.statusCode));});req.end();});assert.equal(badHost,403);
  const proxy=await fetch(app.origin+'/api/geospace/request',{method:'POST',body:JSON.stringify({path:'/v1/projects'})});assert.equal((await proxy.json()).data[0].id,'one');
  const invalid=await fetch(app.origin+'/api/geospace/request',{method:'POST',body:JSON.stringify({path:'/etc/passwd'})});assert.equal(invalid.status,400);
  const change=await fetch(app.origin+'/api/app/components',{method:'POST',body:JSON.stringify({id:'assistant',enabled:false})});assert.equal(change.status,200);
  const denied=await fetch(app.origin+'/api/agent/projects/one');assert.equal(denied.status,400);assert.match((await denied.json()).error,/停用/);
  await app.close();app=await startApp(options);
  const saved=await (await fetch(app.origin+'/api/app/components')).json();assert.equal(saved.components.find(c=>c.id==='assistant').enabled,false);
 } finally {await app.close();await new Promise(resolve=>backend.close(resolve));await rm(home,{recursive:true,force:true});}
});

test('LAN / mobile token pairing mode enforces access token, serves PWA manifest, and records gateway metrics', async () => {
 const home = await mkdtemp(join(tmpdir(), 'geospace-web-lan-'));
 const publicRoot = join(home, 'public');
 await mkdir(publicRoot, { recursive: true });
 await writeFile(publicRoot + '/index.html', '<html><body>mobile-ok</body></html>');
 await writeFile(publicRoot + '/manifest.webmanifest', '{"name":"GeoSpace"}');
 await writeFile(publicRoot + '/mobile-icon.svg', '<svg/>');

 const backend = createServer((req, res) => {
  res.setHeader('content-type', 'application/json');
  res.end(JSON.stringify(req.url.includes('/context') ? { id: 'one', name: 'one', revision: 1, layers: [] } : req.url === '/v1/projects' ? [{ id: 'one', name: 'one' }] : {}));
 });
 await new Promise(resolve => backend.listen(0, '127.0.0.1', resolve));

 const app = await startApp({
  port: 0,
  host: '127.0.0.1',
  accessToken: 'pair-token-xyz',
  home,
  publicRoot,
  backendUrl: 'http://127.0.0.1:' + backend.address().port,
 });
 try {
  // Public PWA metadata accessible without auth
  const manifestRes = await fetch(app.origin + '/manifest.webmanifest');
  assert.equal(manifestRes.status, 200);

  // Unauthenticated API & HTML requests rejected with 401
  const unauthApi = await fetch(app.origin + '/api/app/components');
  assert.equal(unauthApi.status, 401);
  const unauthHtml = await fetch(app.origin + '/?view=mobile');
  assert.equal(unauthHtml.status, 401);

  // Query-token pairing issues HttpOnly cookie and redirects cleanly
  const pairRedirect = await fetch(app.origin + '/?view=mobile&token=pair-token-xyz', { redirect: 'manual' });
  assert.equal(pairRedirect.status, 302);
  assert.equal(pairRedirect.headers.get('location'), '/?view=mobile');
  const setCookie = pairRedirect.headers.get('set-cookie');
  assert.match(setCookie, /geospace_session=pair-token-xyz/);
  assert.match(setCookie, /HttpOnly/);

  // Cookie authentication grants access to mobile shell, access info, gateway proxy, and metrics
  const cookieHeader = setCookie.split(';')[0];
  const mobileRes = await fetch(app.origin + '/?view=mobile', { headers: { cookie: cookieHeader } });
  assert.equal(mobileRes.status, 200);
  assert.equal(await mobileRes.text(), '<html><body>mobile-ok</body></html>');

  const accessInfo = await (await fetch(app.origin + '/api/app/access-info', { headers: { authorization: 'Bearer pair-token-xyz' } })).json();
  assert.equal(accessInfo.token_required, true);
  assert.ok(accessInfo.mobile_urls[0].includes('view=mobile'));

  const proxy = await fetch(app.origin + '/api/geospace/request', {
   method: 'POST',
   headers: { cookie: cookieHeader, 'content-type': 'application/json' },
   body: JSON.stringify({ path: '/v1/projects' }),
  });
  assert.equal((await proxy.json()).data[0].id, 'one');

  const metrics = await (await fetch(app.origin + '/api/app/gateway-metrics', { headers: { cookie: cookieHeader } })).json();
  assert.equal(metrics.rejected_401, 2);
  assert.ok(metrics.proxy_requests >= 1);
  assert.ok(metrics.api_requests >= 3);

  // Agent /answer endpoint rejects missing/stale question_id cleanly with HTTP 400
  const answerRes = await fetch(app.origin + '/api/agent/projects/one/answer', {
   method: 'POST',
   headers: { cookie: cookieHeader, 'content-type': 'application/json' },
   body: JSON.stringify({ question_id: 'nonexistent', answers: {} }),
  });
  assert.equal(answerRes.status, 400);
  assert.match((await answerRes.json()).error, /没有待确认/);
 } finally {
  await app.close();
  await new Promise(resolve => backend.close(resolve));
  await rm(home, { recursive: true, force: true });
 }
});
