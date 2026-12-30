import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {once} from 'node:events';
import {createGeospaceConnection} from '../src/runtime.mjs';

test('Web discovery follows port changes without replaying writes or falling back to a separate GIS',async t=>{
  async function serve(handle){
    const server=createServer((req,res)=>{
      res.setHeader('content-type','application/json');
      res.end(JSON.stringify(handle(req)));
    });
    server.listen(0,'127.0.0.1');
    await once(server,'listening');
    t.after(()=>server.close());
    return 'http://127.0.0.1:'+server.address().port;
  }
  let requests=0;
  const first=await serve(()=>({id:1}));
  const second=await serve(()=>({id:2,requests:++requests}));
  let backend_origin=first;
  const webUrl=await serve(req=>{
    assert.equal(req.url,'/api/geospace/status');
    return {state:'ready',service:{service:'geospace-gis',ready:true},backend_origin};
  });
  const conn=await createGeospaceConnection({webUrl});
  const get=()=>conn.api.data({path:'/v1/projects'});
  assert.equal((await get()).id,1);
  backend_origin=second;
  assert.equal((await conn.api.data({method:'POST',path:'/v1/projects',body:{name:'test'}})).id,2);
  assert.equal(requests,1);
  backend_origin='http://example.invalid';
  await assert.rejects(get(),/loopback/);
  backend_origin=null;
  await assert.rejects(get(),/not ready/);
  assert.equal(requests,1);
  backend_origin=first;
  assert.equal((await (await conn.rawFetch('/v1/projects')).json()).id,1);
  await conn.close();
});
