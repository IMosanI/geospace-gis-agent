import test from 'node:test';
test('browser result publication exposes only the exact project route', () => {
  assert.equal(validateCall({ method: 'POST', path: '/v1/projects/p/browser-results', body: {} }).path, '/v1/projects/p/browser-results');
  for (const path of ['/v1/browser-results', '/v1/projects/p/browser-results/extra']) assert.throws(() => validateCall({ method: 'POST', path, body: {} }), /not exposed/);
});
import assert from 'node:assert/strict';
import { backendOrigin, validateCall } from '../src/gateway.mjs';

test('fixed local backend origin cannot contain credentials, paths or remote URLs', () => {
  assert.equal(backendOrigin(), 'http://127.0.0.1:8768');
  assert.equal(backendOrigin('http://localhost:8000/'), 'http://localhost:8000');
  for (const value of ['https://example.com', 'http://127.0.0.1:8768/path', 'http://name:secret@localhost:8768', 'http://127.0.0.1:8768/?key=x']) assert.throws(() => backendOrigin(value));
});
test('proxy accepts only explicit GIS operations and validated queries', () => {
  assert.equal(validateCall({ method: 'POST', path: '/v1/projects/abc/tasks', body: { tool_id: 'vector.buffer' } }).method, 'POST');
  assert.equal(validateCall({ path: '/v1/projects/abc/tasks/def/events?after=3' }).path.endsWith('after=3'), true);
  assert.equal(validateCall({ path: '/v1/rasters/abc/preview.png?band=2' }).method, 'GET');
  for (const path of ['https://example.com', '//example.com', '/v1/projects/../tools', '/v1/projects/%2e%2e', '/v1/runs', '/v1/projects/x/tasks/y/events?token=x', '/v1/projects/x/tasks/y/events?after=1&after=2']) assert.throws(() => validateCall({ path }));
  assert.throws(() => validateCall({ method: 'POST', path: '/v1/runs', body: {} }));
});
test('body/method/query limits preserve cancellation and revision semantics', () => {
  assert.throws(() => validateCall({ method: 'DELETE', path: '/v1/projects/a/layers/b' }));
  assert.equal(validateCall({ method: 'DELETE', path: '/v1/projects/a/layers/b?revision=2' }).method, 'DELETE');
  assert.throws(() => validateCall({ path: '/health', body: {} }));
  assert.throws(() => validateCall({ method: 'POST', path: '/v1/projects', body: { name: 'x'.repeat(24 * 1024 * 1024) } }));
});

test('installed QGIS metadata and implementations are exposed without enabling arbitrary algorithms', () => {
  for (const path of ['/v1/providers', '/v1/implementations', '/v1/providers/qgis/algorithms', '/v1/providers/qgis/algorithms/native:buffer']) assert.equal(validateCall({ path }).path, path);
  for (const call of [{ method: 'POST', path: '/v1/providers/qgis/algorithms/native:buffer', body: {} }, { path: '/v1/providers/qgis/algorithms/native:buffer&calc.exe' }, { path: '/v1/providers/qgis/algorithms/../script.py' }]) assert.throws(() => validateCall(call));
});

test('file uploads use bounded explicit GIS endpoints, not server paths', () => {
  const upload = { filename: 'schools.fgb', content_base64: 'AAA=' };
  for (const path of ['/v1/files/inspect', '/v1/files/import']) assert.equal(validateCall({ method: 'POST', path, body: upload }).path, path);
  assert.throws(() => validateCall({ path: '/v1/files/inspect' }));
  assert.throws(() => validateCall({ method: 'POST', path: '/v1/files/read', body: { path: '/etc/passwd' } }));
});

test('layer previews and bounded TIFF upload operations are exposed without arbitrary paths',()=>{
 assert.equal(validateCall({path:'/v1/projects/a/layers/b/preview.png'}).method,'GET');
 const fingerprint='a'.repeat(64);
 const versioned='/v1/projects/a/layers/b/preview.png?style='+fingerprint;
 assert.equal(validateCall({path:versioned}).path,versioned);
 for(const path of [versioned+'&style='+fingerprint,versioned+'&band=1',versioned.slice(0,-1),'/v1/rasters/a/preview.png?style='+fingerprint]){
   assert.throws(()=>validateCall({path}));
 }
 for(const path of ['/v1/files/uploads','/v1/files/uploads/ab12/chunks','/v1/files/uploads/ab12/inspect','/v1/files/uploads/ab12/finalize'])assert.equal(validateCall({method:'POST',path,body:{}}).method,'POST');
 assert.equal(validateCall({method:'DELETE',path:'/v1/files/uploads/ab12'}).method,'DELETE');
 for(const path of ['/v1/files/uploads/ab12?revision=1','/v1/projects/a/layers/b/preview.png?band=3','/v1/files/uploads/ab12/file','/v1/files/uploads/../../credentials'])assert.throws(()=>validateCall({method:path.includes('uploads')?'DELETE':'GET',path}));
});

test('CRS catalog forwards encoded Chinese search and bounded category pagination',()=>{
 for(const path of ['/v1/crs/catalog','/v1/crs/catalog?kind=geographic&limit=1&offset=0','/v1/crs/catalog?kind=projected&limit=100&offset=999999999','/v1/crs/catalog?kind=projected&search='+encodeURIComponent('中国 CGCS2000 / 高斯 克吕格')+'&limit=40&offset=80','/v1/crs/catalog?search=EPSG%3A4490']){
  assert.equal(validateCall({path}).path,path);
 }
});

test('CRS catalog rejects invalid categories, pagination, duplicate and unsafe query values',()=>{
 const queries=['kind=vertical','kind=Projected','limit=0','limit=101','limit=-1','limit=1.5','limit=1e2','offset=-1','offset=1.1','offset=1000000000','offset=','kind=geographic&kind=projected','search=a&search=b','limit=20&limit=40','offset=0&offset=40','token=secret','search=%00','search=%1F','search=%7F','search='+encodeURIComponent('中'.repeat(201))];
 for(const query of queries) assert.throws(()=>validateCall({path:'/v1/crs/catalog?'+query}),query);
 assert.throws(()=>validateCall({method:'POST',path:'/v1/crs/catalog',body:{}}));
 assert.throws(()=>validateCall({path:'/v1/crs/EPSG:4326?kind=geographic'}));
});

test('raster input and publication expose only exact bounded project POST routes',()=>{
 for(const suffix of ['input','results']){
  const path='/v1/projects/p/browser-raster-'+suffix;assert.equal(validateCall({method:'POST',path,body:{}}).path,path);
  for(const call of [{path},{method:'POST',path:path+'/extra',body:{}},{method:'POST',path:path+'?revision=1',body:{}}])assert.throws(()=>validateCall(call));
 }
});

test('browser bridge forwards only exact task POST actions',()=>{
 for(const action of ['claim','input','heartbeat','release','result','fallback']){
  const path='/v1/projects/p/tasks/t/browser/'+action;assert.equal(validateCall({method:'POST',path,body:{}}).path,path);
  for(const call of [{path},{method:'POST',path:path+'/extra',body:{}},{method:'POST',path:path+'?token=x',body:{}}])assert.throws(()=>validateCall(call));
 }
});
