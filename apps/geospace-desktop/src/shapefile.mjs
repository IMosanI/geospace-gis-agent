import { constants } from 'node:fs';
import { lstat, open, readdir } from 'node:fs/promises';
import { dirname, basename, isAbsolute, join } from 'node:path';

const stem = name => name.slice(0,-4).normalize('NFC').toLowerCase();
const limit = 16 * 1024 * 1024;
export async function shapeSiblings(path) {
  if(typeof path!=='string'||!isAbsolute(path)||!/[.]shp$/i.test(path))return [];
  const source=await lstat(path);
  if(!source.isFile()||source.size>limit)return [];
  const dir=dirname(path), key=stem(basename(path));
  let total=source.size;
  const result=[];
  for(const entry of await readdir(dir,{withFileTypes:true})){
    const name=entry.name;
    if(!entry.isFile()||!/[.](shx|dbf|prj|cpg|qpj|qix|sbn|sbx)$/i.test(name)||stem(name)!==key)continue;
    const file=await open(join(dir,name),constants.O_RDONLY|(constants.O_NOFOLLOW||0));
    try{
      const stat=await file.stat();
      total+=stat.size;
      if(!stat.isFile()||total>limit||result.length>=15)throw new Error('Shapefile 配套文件合计不得超过 16 MiB 或 16 个文件');
      const bytes=Buffer.alloc(stat.size);
      for (let at=0; at<stat.size;){
        const {bytesRead}=await file.read(bytes,at,stat.size-at,at);
        if(!bytesRead)throw new Error('读取期间配套文件发生变化，请重选');
        at+=bytesRead;
      }
      result.push({name,bytes});
    }finally{await file.close();}
  }
  return result;
}
