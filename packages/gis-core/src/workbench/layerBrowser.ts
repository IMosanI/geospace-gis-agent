import type {Content,Layer} from './api.ts';

function layerCategory(layer:Layer,content:Content){
  if(layer.resource.kind==='wms')return '在线底图 / WMS';
  const kind=content?.kind||(layer.resource.kind==='raster'?'raster':'vector');
  if(kind==='vector')return '矢量图层';
  const role=content?.descriptor?.role;
  if(['dem','elevation'].includes(role))return '高程栅格';
  if(['classification','mask'].includes(role)||/变化|掩膜|Otsu|滤波|分类/.test(layer.name))return '变化与分类栅格';
  if(['ndvi','ndwi','mndwi','ndbi','pca','enhanced'].includes(role)||/MNDWI|NDWI|NDVI|NDBI|指数|主成分/i.test(layer.name))return '光谱与指数栅格';
  return '遥感影像与栅格';
}

type Group={name?:string;members:string[];collapsed:boolean};

// Preserve original indices for reordering. Range selection follows the displayed rows.
export function browseLayers(layers:Layer[],contents:Record<string,Content>,groups:Group[],grouped:boolean,query:string,scope:string,flags:import("./MapHistory.tsx").Flags={}){
  const filtering=!!query||scope!=='all';
  const filtered=layers.map((layer,index)=>({layer,index})).filter(({layer})=>{
    const content=contents[layer.id];
    const kind=content?.kind??layer.resource.kind;
    if(scope==='favorite'&&!flags[layer.id]?.favorite||scope==='locked'&&!flags[layer.id]?.locked)return false;
    if(scope==='visible'&&!layer.visible||scope==='hidden'&&layer.visible)return false;
    if(['wms','vector','raster'].includes(scope)&&scope!==kind)return false;
    return !query||[layer.name,layerCategory(layer,content),content?.descriptor?.crs,content?.descriptor?.role]
      .some(text=>text?.toLocaleLowerCase().includes(query));
  });
  const groupedEntries=grouped?Array.from(filtered.reduce((map,item)=>{
    const group=layerCategory(item.layer,contents[item.layer.id]);
    const list=map.get(group)||[];
    list.push(item);
    map.set(group,list);
    return map;
  },new Map<string,Array<{layer:Layer;index:number}>>()).entries()):[];
  const membership=new Map<string,number>();
  groups.forEach((g,i)=>g.members.forEach(id=>membership.set(id,i)));
  const buckets=groups.map(()=>[] as typeof filtered);
  const ungrouped:typeof filtered=[];
  for(const item of filtered){
    const bucket=membership.get(item.layer.id);
    (bucket===undefined?ungrouped:buckets[bucket]).push(item);
  }
  // Qualified group paths keep nested trees compatible with older project readers.
  const paths=groups.map(g=>g.name||'');
  const tree=groups.map((_,i)=>i).sort((a,b)=>paths[a].localeCompare(paths[b],'zh-CN'));
  const ancestors=paths.map(path=>tree.filter(k=>paths[k]&&path.startsWith(paths[k]+'/')));
  const shown=tree.filter(i=>filtering||!ancestors[i].some(k=>groups[k].collapsed));
  const ordered=(grouped?groupedEntries.flatMap(([,items])=>items):
    [...shown.flatMap(i=>filtering||!groups[i].collapsed?buckets[i]:[]),...ungrouped]).map(x=>x.layer);
  const count=filtered.filter(x=>x.layer.visible).length;
  return {shown,ancestors,filtered,groupedEntries,buckets,ungrouped,ordered,count};
}
