import test from 'node:test';
import {execFileSync} from 'node:child_process';
import assert from 'node:assert/strict';
import {mkdtemp,mkdir,writeFile,symlink,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createManagedRuntime,runtimeCompatibilityProblem,resolveRuntimeRoot} from '@geospace/gis-core/server';
import {serviceSelection} from '../src/host.mjs';

test('auto preserves existing service addresses and bundled selection is explicit',()=>{
 assert.equal(serviceSelection({backendUrl:'http://127.0.0.1:18768'},{}),'http://127.0.0.1:18768');
 assert.equal(serviceSelection({serviceMode:'bundled',backendUrl:'http://127.0.0.1:18768'},{}),undefined);
 assert.equal(serviceSelection({serviceMode:'bundled'},{GEOSPACE_BACKEND_URL:'http://127.0.0.1:18769'}),'http://127.0.0.1:18769');
});

test('separate runtimes resolve explicit, environment, shared and legacy locations in order',async t=>{
 const root=await mkdtemp(join(tmpdir(),'gis-shared-'));t.after(()=>rm(root,{recursive:true,force:true}));
 const shared=join(root,'.geospace','runtimes',process.platform+'-'+process.arch),legacy=join(root,'legacy');
 await mkdir(shared,{recursive:true});await writeFile(join(shared,'manifest.json'),'{}');
 await mkdir(legacy);await writeFile(join(legacy,'manifest.json'),'{}');
 const options={home:root,env:{},legacyRoot:legacy};
 assert.equal(await resolveRuntimeRoot('/explicit',options),'/explicit');
 assert.equal(await resolveRuntimeRoot(undefined,{...options,env:{GEOSPACE_RUNTIME_ROOT:'/environment'}}),'/environment');
 assert.equal(await resolveRuntimeRoot(undefined,options),shared);
 await rm(join(shared,'manifest.json'));assert.equal(await resolveRuntimeRoot(undefined,options),legacy);
});

const fixture=`import argparse,json,os,sys,threading
from http.server import HTTPServer,BaseHTTPRequestHandler
p=argparse.ArgumentParser();p.add_argument('--port',type=int);p.add_argument('--state-dir');p.add_argument('--instance');a=p.parse_args()
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps({'service':'geospace-gis','ready':True,'runtime':{'pid':os.getpid(),'instance_id':a.instance,'qgis_executable':os.environ.get('GEOSPACE_QGIS_EXECUTABLE')}}).encode())
 def log_message(self,*args):pass
s=HTTPServer(('127.0.0.1',a.port),Handler)
def lifetime():
 sys.stdin.readline();s.shutdown()
threading.Thread(target=lifetime,daemon=True).start();s.serve_forever()
`;

test('managed runtime starts once, stops its owned child, and can restart on the same data directory',{skip:process.platform==='win32'},async t=>{
 const root=await mkdtemp(join(tmpdir(),'gis-runtime-'));t.after(()=>rm(root,{recursive:true,force:true}));
 await mkdir(join(root,'backend/app'),{recursive:true});await writeFile(join(root,'backend/app/managed_service.py'),fixture);
 // macOS /usr/bin/python3 may be a developer-tools launcher that cannot be symlinked.
 const python = execFileSync('python3',['-c','import sys; print(sys.executable)'],{encoding:'utf8'}).trim();
 await symlink(python,join(root,'python'));
 await writeFile(join(root,'manifest.json'),JSON.stringify({format:1,platform:process.platform+'-'+process.arch,python:'python',backend:'backend'}));
 const runtime=await createManagedRuntime({runtimeRoot:root,dataDirectory:join(root,'data'),qgisExecutable:'/test/QGIS with spaces/bin/qgis_process',startupTimeout:5000});t.after(()=>runtime.stop());
 await Promise.all([runtime.start(),runtime.start(),runtime.ready()]);assert.equal(runtime.info().state,'ready');
 const first=await (await fetch(runtime.origin+'/v1/system/status')).json();
 assert.equal(first.runtime.qgis_executable,'/test/QGIS with spaces/bin/qgis_process');
 await runtime.stop();assert.equal(runtime.info().state,'stopped');await assert.rejects(fetch(runtime.origin));
 await runtime.start();const next=await (await fetch(runtime.origin+'/v1/system/status')).json();
 assert.notEqual(first.runtime.pid,next.runtime.pid);assert.equal(runtime.info().data_directory,join(root,'data'));
});

test('missing platform runtime reports actionable failure without using system Python',async t=>{
 const root=await mkdtemp(join(tmpdir(),'gis-missing-'));t.after(()=>rm(root,{recursive:true,force:true}));
 const runtime=await createManagedRuntime({runtimeRoot:root,dataDirectory:join(root,'data')});
 assert.equal(runtime.info().state,'failed');await assert.rejects(runtime.start(),/对应平台 GIS 运行包/);await runtime.stop();
});

test('native dependency minimums reject musl, old glibc and old macOS before launch',()=>{
 const linux={glibc:'2.28'},mac={darwin:'24.0',macos:'15.0'};
 assert.match(runtimeCompatibilityProblem(linux,{platform:'linux',glibc:undefined}),/musl/);
 assert.match(runtimeCompatibilityProblem(linux,{platform:'linux',glibc:'2.27'}),/2.28/);
 assert.equal(runtimeCompatibilityProblem(linux,{platform:'linux',glibc:'2.28'}),'');
 assert.equal(runtimeCompatibilityProblem(linux,{platform:'linux',glibc:'2.40'}),'');
 assert.match(runtimeCompatibilityProblem(mac,{platform:'darwin',darwin:'23.6.0'}),/macOS 15.0/);
 assert.equal(runtimeCompatibilityProblem(mac,{platform:'darwin',darwin:'24.0.0'}),'');
 assert.equal(runtimeCompatibilityProblem(mac,{platform:'darwin',darwin:'25.1.0'}),'');
});
