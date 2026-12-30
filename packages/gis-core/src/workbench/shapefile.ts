// File inputs expose no parent path. Only search a directory explicitly chosen
// in this tab, or siblings of a real File resolved by the desktop preload.
const component = /\.(shp|shx|dbf|prj|cpg|qpj|qix|sbn|sbx)$/i;
const key = (name:string) => name.normalize('NFC').toLowerCase();
const stem = (name:string) => key(name.replace(component, ''));
const parent = (file:File) => file.webkitRelativePath?.split('/').slice(0,-1).join('/') || '';
const groupKey = (file:File) => parent(file) + '/' + stem(file.name);
export const isShp = (file:File) => /\.shp$/i.test(file.name);
export const shapeFiles = (files:File[]) => files.filter(file=>component.test(file.name));
export function groupImports(files:File[]):File[][] {
  const groups = new Map<string,File[]>(), queue:File[][]=[];
  for (const file of files) {
    if (!component.test(file.name)) { queue.push([file]); continue; }
    const id=groupKey(file);
    if (!groups.has(id)) { const group:File[]=[]; groups.set(id,group); queue.push(group); }
    groups.get(id)!.push(file);
  }
  return queue;
}

export function folderGroups(files:File[]) {
  return groupImports(shapeFiles(files)).filter(group=>group.some(isShp));
}

type Directory = {
  values():AsyncIterable<{kind:string; name:string; getFile():Promise<File>}>;
  queryPermission():Promise<string>;
};
type Desktop = {shapeSiblings?(file:File):Promise<{name:string;bytes:Uint8Array}[]>};
let directory: Directory|undefined;
async function matching(dir:Directory,primary:File) {
  const candidates:File[]=[];
  for await (const entry of dir.values()) {
    if (entry.kind==='file' && component.test(entry.name) && stem(entry.name)===stem(primary.name)) {
      candidates.push(await entry.getFile());
      if(candidates.length>16)throw new Error('同名配套文件过多，请检查文件夹');
    }
  }
  return candidates;
}

// Do not join matching filenames belonging to a different dataset. Fail on
// ambiguity even for byte-identical copies (their DBFs may be different).
export async function matchFolder(primary:File,files:File[],automatic=false) {
  const groups=folderGroups(files).filter(group=>stem(group[0].name)===stem(primary.name));
  if(groups.length!==1 || groups[0].filter(isShp).length!==1)
    throw new Error('请直接选择包含 '+primary.name+' 的文件夹，并确认其中只有一份同名 SHP。');
  const original=groups[0].find(isShp)!;
  if(primary.size>16*1024*1024)throw new Error('Shapefile 配套文件合计不得超过 16 MiB');
  if(original.size!==primary.size || (automatic && original.lastModified!==primary.lastModified))
    throw new Error('文件夹中的同名 SHP 与已选文件不一致，请重新选择。');
  const a=new Uint8Array(await primary.arrayBuffer()), b=new Uint8Array(await original.arrayBuffer());
  if(!a.every((value,i)=>value===b[i]))throw new Error('文件夹中的同名 SHP 与已选文件内容不同，已停止匹配。');
  return [primary,...groups[0].filter(f=>!isShp(f))];
}

export async function chooseDirectory(primary:File) {
  const dir:Directory=await (window as any).showDirectoryPicker({id:'geospace-shp',mode:'read'});
  const files=await matchFolder(primary,await matching(dir,primary));
  directory=dir;
  return files;
}

export async function discoverShape(primary:File,selected:File[]) {
  const desktop:Desktop|undefined=(window as any).geospaceDesktop;
  let matches:File[]=[];
  if(desktop?.shapeSiblings) {
    const siblings=await desktop.shapeSiblings(primary);
    matches=siblings.map(({name,bytes})=>new File([new Uint8Array(bytes)],name));
  } else if(directory && !parent(primary) && await directory.queryPermission()==='granted') {
    const candidates=await matching(directory,primary);
    if(candidates.some(isShp))matches=await matchFolder(primary,candidates,true);
  }
  const existing=new Set(selected.map(file=>key(file.name)));
  return [...selected,...matches.filter(file=>!existing.has(key(file.name)))];
}
