import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,writeFile,rm,symlink} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {shapeSiblings} from '../src/shapefile.mjs';

test('desktop reads only regular same-stem Shapefile companions',async t=>{
  const dir=await mkdtemp(join(tmpdir(),'gs-shape-'));
  t.after(()=>rm(dir,{recursive:true,force:true}));
  for(const name of ['区域.SHP','区域.shX','区域.dbf','区域.prj','其他.dbf','区域.txt']){
    await writeFile(join(dir,name),name);
  }
  if(process.platform!=='win32')await symlink(join(dir,'其他.dbf'),join(dir,'区域.cpg'));
  const found=await shapeSiblings(join(dir,'区域.SHP'));
  assert.deepEqual(found.map(f=>f.name).sort(),['区域.dbf','区域.prj','区域.shX']);
  assert.ok(found.every(f=>f.bytes.toString()===f.name));
  assert.deepEqual(await shapeSiblings(join(dir,'区域.txt')),[]);
  assert.deepEqual(await shapeSiblings('区域.shp'),[]);
});
