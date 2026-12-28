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

test('agent optimization routes expose bounded summary context, server wait, preflight and pipelines', () => {
 assert.equal(validateCall({ path: '/v1/projects/p1/context?detail=summary' }).path, '/v1/projects/p1/context?detail=summary');
 assert.equal(validateCall({ path: '/v1/projects/p1/context?detail=full' }).path, '/v1/projects/p1/context?detail=full');
 assert.equal(validateCall({ path: '/v1/projects/p1/tasks/t1/wait?timeout=30' }).path, '/v1/projects/p1/tasks/t1/wait?timeout=30');
 assert.equal(validateCall({ path: '/v1/projects/p1/model-runs/r1/wait?timeout=60' }).path, '/v1/projects/p1/model-runs/r1/wait?timeout=60');
 assert.equal(validateCall({ method: 'POST', path: '/v1/projects/p1/tasks/preflight', body: {} }).path, '/v1/projects/p1/tasks/preflight');
 assert.equal(validateCall({ method: 'POST', path: '/v1/projects/p1/pipelines', body: {} }).path, '/v1/projects/p1/pipelines');

 for (const bad of [
  '/v1/projects/p1/context?detail=raw',
  '/v1/projects/p1/context?detail=summary&detail=full',
  '/v1/projects/p1/tasks/t1/wait?timeout=0',
  '/v1/projects/p1/tasks/t1/wait?timeout=61',
  '/v1/projects/p1/model-runs/r1/wait?foo=bar',
  '/v1/projects/p1/pipelines/extra',
  '/v1/projects/p1/pipelines?wait_seconds=0',
  '/v1/projects/p1/pipelines/pipe-a?wait_seconds=61',
  '/v1/projects/p1/pipelines/pipe-a?wait_seconds=-1',
  '/v1/projects/p1/pipelines/pipe-a?wait_seconds=0&wait_seconds=30',
  '/v1/projects/p1/pipelines/pipe-a/cancel',
 ]) {
  assert.throws(() => validateCall({ path: bad }), bad);
 }
});

test('format conversion and multi-format export routes are explicitly validated', () => {
 assert.equal(validateCall({ path: '/v1/formats' }).path, '/v1/formats');
 assert.equal(validateCall({ method: 'POST', path: '/v1/files/convert', body: { format: 'gpkg' } }).path, '/v1/files/convert');
 assert.equal(validateCall({ method: 'POST', path: '/v1/datasets/ds-1/export', body: { format: 'shapefile' } }).path, '/v1/datasets/ds-1/export');
 assert.equal(validateCall({ method: 'POST', path: '/v1/rasters/r-1/export', body: { format: 'cog' } }).path, '/v1/rasters/r-1/export');
 assert.equal(validateCall({ method: 'POST', path: '/v1/artifacts/a-1/export', body: { format: 'fgb' } }).path, '/v1/artifacts/a-1/export');
 assert.equal(validateCall({ method: 'POST', path: '/v1/projects/p-1/layers/l-1/export', body: { format: 'kml' } }).path, '/v1/projects/p-1/layers/l-1/export');

 assert.throws(() => validateCall({ method: 'POST', path: '/v1/formats', body: {} }), /not exposed/);
 assert.throws(() => validateCall({ path: '/v1/files/convert' }), /not exposed/);
 assert.throws(() => validateCall({ method: 'POST', path: '/v1/datasets/ds-1/export/extra', body: {} }), /not exposed/);
 assert.throws(() => validateCall({ method: 'POST', path: '/v1/projects/p-1/layers/l-1/export?format=gpkg', body: {} }), /invalid GIS query/);
});

test('terrain tile reference base plane and clamp query params are validated', () => {
 assert.equal(validateCall({ path: '/v1/projects/p1/layers/l1/terrain/r1/10/512/256.png?base=-50.5&clamp=1' }).path, '/v1/projects/p1/layers/l1/terrain/r1/10/512/256.png?base=-50.5&clamp=1');
 assert.equal(validateCall({ path: '/v1/projects/p1/layers/l1/terrain/r1/0/0/0.png' }).path, '/v1/projects/p1/layers/l1/terrain/r1/0/0/0.png');
 assert.throws(() => validateCall({ path: '/v1/projects/p1/layers/l1/terrain/r1/10/512/256.png?base=99999' }), /invalid GIS query/);
 assert.throws(() => validateCall({ path: '/v1/projects/p1/layers/l1/terrain/r1/10/512/256.png?clamp=2' }), /invalid GIS query/);
});

test('QGIS standalone project import route is exposed only on exact POST path', () => {
 assert.equal(validateCall({ method: 'POST', path: '/v1/project-packages/qgis', body: { request_key: 'k', xml: '<qgis/>' } }).path, '/v1/project-packages/qgis');
 assert.throws(() => validateCall({ path: '/v1/project-packages/qgis' }), /not exposed/);
 assert.equal(validateCall({ method: 'POST', path: '/v1/project-packages/arcgis', body: { request_key: 'k', content: '{}' } }).path, '/v1/project-packages/arcgis');
 assert.throws(() => validateCall({ path: '/v1/project-packages/arcgis' }), /not exposed/);
  assert.equal(validateCall({ method: 'POST', path: '/v1/projects/p1/layers/l1/style-file/import', body: { revision: 1, filename: 's.qml', content: '<qgis/>' } }).path, '/v1/projects/p1/layers/l1/style-file/import');
  assert.equal(validateCall({ method: 'POST', path: '/v1/projects/p1/layers/l1/style-file/export', body: { format: 'lyrx' } }).path, '/v1/projects/p1/layers/l1/style-file/export');
  assert.equal(validateCall({ method: 'POST', path: '/v1/projects/p1/models/import-desktop', body: { filename: 'a.model3', content_text: '<Option/>' } }).path, '/v1/projects/p1/models/import-desktop');
  assert.equal(validateCall({ method: 'POST', path: '/v1/projects/p1/models/export-desktop', body: { format: 'qgis_model3', graph: {} } }).path, '/v1/projects/p1/models/export-desktop');
  assert.throws(() => validateCall({ path: '/v1/projects/p1/models/import-desktop' }), /not exposed/);
  assert.throws(() => validateCall({ method: 'POST', path: '/v1/projects/p1/models/export-desktop/extra', body: {} }), /not exposed/);
  assert.throws(() => validateCall({ method: 'POST', path: '/v1/projects/p1/models/export-desktop?format=qgis_model3', body: {} }), /invalid GIS query/);
});

test('project pipeline receipts accept only bounded waits and explicit cancellation', () => {
  const path = '/v1/projects/p1/pipelines';
  for (const suffix of ['', '/pipe-1', '/pipe-1?wait_seconds=0', '/pipe-1?wait_seconds=60']) {
    assert.equal(validateCall({ path: path + suffix }).path, path + suffix);
  }
  const cancel = path + '/pipe-1/cancel';
  assert.equal(validateCall({ method: 'POST', path: cancel }).path, cancel);
  assert.throws(() => validateCall({ method: 'POST', path: cancel + '?wait_seconds=1' }));
});

test('desktop bridge only exposes project-scoped bounded session methods and completed outputs', () => {
 const root='/v1/projects/p/desktop-sessions', sid='34864b9c-d3ba-47b0-9408-642f4d91d62e', session=root+'/'+sid;
 for(const path of [root,'/v1/projects/p/desktop-completed-outputs'])assert.equal(validateCall({path}).method,'GET');
 for(const path of [session,session+'/close'])assert.equal(validateCall({method:'POST',path,body:{}}).path,path);
 for(const input of [
  {path:session}, {method:'POST',path:root,body:{}}, {method:'PATCH',path:session,body:{}},
  {method:'POST',path:root+'/bad',body:{}}, {method:'POST',path:session+'/open',body:{}},
  {method:'POST',path:session+'?after=1',body:{}}, {path:root+'?q=1'},
  {path:'/v1/projects/p/desktop-completed-outputs/foo'}, {method:'POST',path:'/v1/projects/p/desktop-completed-outputs'},
 ])assert.throws(()=>validateCall(input));
});

test('map linkage exposes only list, publish and close under the project and a canonical v4 session', () => {
  const root = '/v1/projects/p/map-links', session = root + '/34864b9c-d3ba-47b0-9408-642f4d91d62e';
  assert.equal(validateCall({path: root}).method, 'GET');
  for (const path of [session, session + '/close']) assert.equal(validateCall({method: 'POST', path, body: {}}).path, path);
  for (const [path, body] of [[session, undefined], [session, {text: 'x'.repeat(4096)}], [session + '/close', {x: 1}]])
    assert.throws(() => validateCall({method:'POST', path, body}));
  for (const [method, path] of [
    ['GET', session], ['POST', root], ['PUT', session], ['PATCH', session], ['DELETE', session], ['GET', session + '/close'],
    ['POST', root + '/not-a-uuid'], ['POST', root + '/34864b9c-d3ba-17b0-9408-642f4d91d62e'],
    ['POST', session + '/open'], ['POST', session + '/close/extra'], ['GET', root + '?project=x'],
    ['POST', session + '?revision=1'], ['GET', '/v1/map-links'], ['POST', '/v1/projects/p/map-links/../desktop-sessions'],
  ]) assert.throws(() => validateCall({method, path}));
});

test('map recipe route exposes only the declared immutable recipe asset',()=>{
 assert.equal(validateCall({path:'/v1/artifacts/map-a/assets/recipe.json'}).path,'/v1/artifacts/map-a/assets/recipe.json');
 for(const item of ['other.json','../recipe.json','recipe.json.bak','recipe%2ejson']) assert.throws(()=>validateCall({path:'/v1/artifacts/map-a/assets/'+item}));
 assert.throws(()=>validateCall({method:'POST',path:'/v1/artifacts/map-a/assets/recipe.json',body:{}}));
});

test('assistant result gateway permits only bounded scoped GET catalog, exact task, preview and map assets',()=>{
 for(const suffix of ['', '/task-a','/task-a/preview.png','/task-a/asset/pdf','/task-a/asset/svg','/task-a/asset/png','/task-a/asset/jpg']){
  const path='/v1/projects/project-a/assistant-results'+suffix;
  assert.equal(validateCall({path}).path,path);
 }
 for(const suffix of ['/task-a/asset/exe','/task-a/asset/../../pdf','/task-a/asset/recipe.json','/task-a/other.png','?limit=1000','/task-a?path=/tmp','/task-a/preview%2Epng']){
  assert.throws(()=>validateCall({path:'/v1/projects/project-a/assistant-results'+suffix}));
 }
 assert.throws(()=>validateCall({method:'POST',path:'/v1/projects/project-a/assistant-results/task-a',body:{}}));
});
