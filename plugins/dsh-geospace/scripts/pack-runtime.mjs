// Pack exactly one native runtime alongside the common DSH client/Host modules.
import {cp,mkdir,readFile,writeFile,rename,rm,readdir} from 'node:fs/promises';
import {join,resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
const plugin=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const repo=resolve(plugin,'../..');
const [platform,output=join(repo,'releases')]=process.argv.slice(2);
if(!['win32-x64','linux-x64','linux-arm64','darwin-x64','darwin-arm64'].includes(platform))throw new Error('Select a supported runtime platform.');
const manifest=JSON.parse(await readFile(join(plugin,'dist/runtime',platform,'manifest.json'),'utf8'));
if(manifest.platform!==platform||manifest.development)throw new Error('A production runtime is required.');
const stage=join(repo,'.state/platform-pack',platform);
await rm(stage,{recursive:true,force:true});await mkdir(join(stage,'dist'),{recursive:true});
for(const name of await readdir(join(plugin,'dist'))){
  if(name!=='runtime')await cp(join(plugin,'dist',name),join(stage,'dist',name),{recursive:true});
}
await cp(join(plugin,'dist/runtime',platform),join(stage,'dist/runtime',platform),{recursive:true});
for(const name of ['cordis.patch.yml','README.md','THIRD_PARTY_NOTICES.md'])await cp(join(plugin,name),join(stage,name));
await mkdir(join(stage,'scripts'));await cp(join(plugin,'scripts/check-runtime.mjs'),join(stage,'scripts/check-runtime.mjs'));
const pkg=JSON.parse(await readFile(join(plugin,'package.json'),'utf8'));
pkg.files=['dist','cordis.patch.yml','README.md','THIRD_PARTY_NOTICES.md'];
pkg.os=[platform.split('-')[0]];pkg.cpu=[platform.split('-')[1]];
// The staged package is a release, not another source checkout.
pkg.scripts={prepack:'node scripts/check-runtime.mjs'};
await writeFile(join(stage,'package.json'),JSON.stringify(pkg,null,2)+'\n');
const destination=resolve(output);await mkdir(destination,{recursive:true});
const packed=spawnSync(process.platform==='win32'?'npm.cmd':'npm',['pack','--json','--pack-destination',destination],{cwd:stage,encoding:'utf8',shell:process.platform==='win32',maxBuffer:16*1024*1024});
if(packed.status!==0)throw new Error(packed.stderr||packed.stdout);
const result=JSON.parse(packed.stdout)[0],filename='geospace-dsh-gis-'+pkg.version+'-'+platform+'.tgz';
await rename(join(destination,result.filename),join(destination,filename));
const receipt={platform,version:pkg.version,filename,bytes:result.size,unpacked_bytes:result.unpackedSize,entries:result.entryCount,sha256:createHash('sha256').update(await readFile(join(destination,filename))).digest('hex')};
await writeFile(join(destination,filename+'.json'),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt));
