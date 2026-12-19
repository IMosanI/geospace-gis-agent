import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {createServer} from 'node:http';
import {Readable} from 'node:stream';
import {clientFor} from '../src/gateway.mjs';
import {registerCore} from '../src/server-routes.mjs';
import {compileComponent,domHarness,React} from './helpers/react-dom.mjs';

const layerPath='/v1/projects/p/layers/l/content';
const routePath='/api/geospace/download';
const original='/v1/rasters/source/download.tif',projected='/v1/rasters/projected/download.tif';
const provenance={kind:'uploaded_file',storage:'managed_projected_tiff',original_managed:true,original_id:'source',filename:'鄱阳湖.tiff'};
function downloadRoute(api){
  const routes=[];
  registerCore({connection:{fetch:{register:r=>routes.push(r)}}},api);
  return routes.find(r=>r.path===routePath);
}
const request=(variant='')=>new Request('http://host.test'+routePath+'?project_id=p&layer_id=l'+variant);

test('managed reprojected layer streams original above 32 MiB, without substituting the projection',async()=>{
  const paths=[],prefix=Buffer.from([0x49,0x49,0x2a,0x00]),chunk=Buffer.alloc(65536,0x5a),count=513;
  let finish;
  const server=createServer((req,res)=>{
    paths.push(req.url);
    if(req.url===layerPath){
      res.writeHead(200,{'content-type':'application/json'});
      res.end(JSON.stringify({kind:'raster',descriptor:{provenance},download_url:projected}));
    }else if(req.url===original){
      res.writeHead(200,{'content-type':'image/tiff','content-length':prefix.length+count*chunk.length});
      res.write(prefix);
      finish=()=>Readable.from((function*(){for(let i=0;i<count;i++)yield chunk;})()).pipe(res);
    }else if(req.url===projected){
      res.writeHead(200,{'content-type':'image/tiff'});res.end('projected copy');
    }else res.writeHead(404).end();
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  try{
    const route=downloadRoute(clientFor('http://127.0.0.1:'+server.address().port));
    const result=await route.fetch(request('&variant=original'));
    assert.equal(result.status,200);
    assert.equal(result.headers.get('content-length'),String(prefix.length+count*chunk.length));
    assert.ok(result.headers.get('content-disposition').includes(encodeURIComponent(provenance.filename)));
    const reader=result.body.getReader(),first=await reader.read();
    assert.deepEqual(Buffer.from(first.value),prefix); // Upstream has not released the remaining bytes.
    finish();
    const actual=createHash('sha256').update(first.value),expected=createHash('sha256').update(prefix);
    for(let i=0;i<count;i++)expected.update(chunk);
    for(;;){const item=await reader.read();if(item.done)break;actual.update(item.value);}
    assert.equal(actual.digest('hex'),expected.digest('hex'));
    assert.equal(await (await route.fetch(request())).text(),'projected copy');
    assert.deepEqual(paths,[layerPath,original,layerPath,projected]);
  }finally{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
});

test('an unchanged managed TIFF is its own original; a package restore does not retain source bytes',async()=>{
  let source={kind:'uploaded_file',storage:'managed_original_tiff',filename:'scene.tif'};
  const streamed=[];
  const route=downloadRoute({
    data:async()=>({kind:'raster',descriptor:{provenance:source},download_url:original}),
    stream:async({path})=>{streamed.push(path);return new Response('source');}
  });
  assert.equal(await (await route.fetch(request('&variant=original'))).text(),'source');
  source={...provenance,package_import:{origin:{}}};
  assert.equal((await route.fetch(request('&variant=original'))).status,404);
  assert.deepEqual(streamed,[original]);
});

test('workbench original action uses the scoped native download, while the projected action keeps its own bytes',async t=>{
  const PaneActions=await compileComponent(new URL('../src/workbench/PaneActions.tsx',import.meta.url),'PaneActions');
  const v=await domHarness();t.after(()=>v.cleanup());
  const links=[],calls=[],errors=[];
  v.window.HTMLAnchorElement.prototype.click=function(){links.push([this.getAttribute('href'),this.download]);};
  globalThis.fetch=async(_url,init)=>{
    calls.push(JSON.parse(init.body).path);
    return Response.json({status:200,data:{kind:'raster',download_url:projected}});
  };
  const layer={id:'l',name:'复投影',resource:{kind:'raster',id:'projected'}};
  const project={id:'p',view:{crs:'EPSG:3857'},layers:[layer]};
  await v.render(React.createElement(PaneActions,{tools:{manager:{},project,ids:['l'],failure:e=>errors.push(e)},
    contents:{l:{kind:'raster',descriptor:{id:'projected',crs:'EPSG:3857',provenance}}}}));
  const button=label=>[...v.container.querySelectorAll('button')].find(b=>b.textContent===label);
  await v.click(button('下载原件'));
  assert.deepEqual(calls,[]);
  await v.click(button('下载投影副本'));
  assert.deepEqual(calls,[layerPath]);
  assert.deepEqual(links,[[routePath+'?project_id=p&layer_id=l&variant=original',provenance.filename],
                          [routePath+'?project_id=p&layer_id=l',layer.name+'.tif']]);
  assert.deepEqual(errors,[]);
});
