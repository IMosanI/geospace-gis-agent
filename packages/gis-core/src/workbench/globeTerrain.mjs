const UNIT_FACTORS = {
  m: 1, meter: 1, meters: 1, metre: 1, metres: 1,
  km: 1000, kilometer: 1000, kilometers: 1000, kilometre: 1000, kilometres: 1000,
  cm: 0.01, centimeter: 0.01, centimetre: 0.01,
  mm: 0.001, millimeter: 0.001, millimetre: 0.001,
  ft: 0.3048, foot: 0.3048, feet: 0.3048,
  'us survey foot': 1200 / 3937, us_survey_foot: 1200 / 3937, 'us-ft': 1200 / 3937,
};
// Selection and tile addressing are shared by the settings menu and globe adapter.
export function terrainLayers(layers,contents){
  return layers.filter(layer=>contents[layer.id]?.kind==='raster' && contents[layer.id].descriptor?.count===1);
}
export function activeTerrain(layers,contents,source='auto'){
  const rasters=terrainLayers(layers,contents).filter(layer=>layer.visible);
  if(source!=='auto')return rasters.find(layer=>layer.id===source);
  return rasters.find(layer=>{
    const d=contents[layer.id].descriptor;
    if(/^(dem|elevation)$/i.test(d.role))return true;
    if(d.role&&d.role!=='generic')return false;
    return [layer.name,d.name,d.bands?.[0]?.name,d.provenance?.filename].some(name=>
      /(?:^|[^a-z])(?:[ag]?dem|dtm|dsm|elevation)(?:[^a-z]|$)|高程|数字地形/i.test(name||''));
  });
}
export function demElevationStats(content){
  const band=content?.descriptor?.bands?.[0];
  if(!band)return null;
  const unit=(band.unit||'m').trim().toLowerCase();
  const factor=UNIT_FACTORS[unit];
  if(!factor)return null;
  const scale=Number.isFinite(band.scale)?band.scale:1;
  const offset=Number.isFinite(band.offset)?band.offset:0;
  const convert=v=>Number.isFinite(v)?Math.round(((v*scale+offset)*factor)*10)/10:null;
  const min=convert(band.minimum),max=convert(band.maximum),mean=convert(band.mean);
  if(min===null&&max===null&&mean===null)return null;
  return {min,mean,max};
}
export function tileSource(project,layer,content,{base=0,clamp=false}={}){
  const d=content.descriptor;
  const [west,south,east,north]=d.bounds;
  const pixelsPerWorld=360*d.width/Math.max(east-west,1e-9);
  const query=new URLSearchParams();
  const roundedBase=Number.isFinite(Number(base))?Number(Number(base).toFixed(2)):0;
  if(roundedBase!==0)query.set('base',String(roundedBase));
  if(clamp)query.set('clamp','1');
  const suffix=query.toString()?`?${query.toString()}`:'';
  return {type:'raster-dem',encoding:'terrarium',tileSize:256,bounds:[west,south,east,north],
    maxzoom:Math.max(0,Math.min(22,Math.ceil(Math.log2(pixelsPerWorld/256)))),
    tiles:['gsdem://tiles/v1/projects/'+project+'/layers/'+layer.id+'/terrain/'+d.id+'/{z}/{x}/{y}.png'+suffix]};
}
export async function loadTerrainTile(request,abort,api){
  const parsed=new URL(request.url);
  const path=parsed.pathname+parsed.search;
  const response=await api('GET',path,undefined,abort.signal);
  return {data:Uint8Array.from(atob(response.data),c=>c.charCodeAt(0)).buffer};
}

// MapLibre transfers buffers to workers. Retain a private copy per URL and
// cancel the upstream request only after every pane has released its reader.
export function tilePool(load,limit=96){
 const cache=new Map();
 return (request,abort)=>{
   const url=request.url;
   let entry=cache.get(url);
   if(!entry){
     const controller=new AbortController();
     entry={controller,readers:0,ready:false};
     entry.promise=load(request,controller).then(({data})=>{
       entry.ready=true;
       for(const [key,value] of cache)if(cache.size>limit&&value.ready)cache.delete(key);
       return data;
     }).catch(err=>{if(cache.get(url)===entry)cache.delete(url);throw err;});
     cache.set(url,entry);
   }else{cache.delete(url);cache.set(url,entry);}
   entry.readers++;
   let released=false;
   const release=()=>{
     if(released)return;
     released=true;
     if(!--entry.readers&&!entry.ready){cache.delete(url);entry.controller.abort();}
   };
   if(abort.signal.aborted)release();
   else abort.signal.addEventListener('abort',release,{once:true});
   return entry.promise.then(data=>({data:data.slice(0)})).finally(()=>{
     abort.signal.removeEventListener('abort',release);release();
   });
 };
}

// Approximate solar position at local solar time, not civil clock time.
export function solarLight(latitude,day,hour){
 const rad=Math.PI/180,lat=latitude*rad,h=(hour-12)*15*rad;
 const dec=23.44*rad*Math.sin(2*Math.PI*(day-81)/365);
 const altitude=Math.asin(Math.sin(lat)*Math.sin(dec)+Math.cos(lat)*Math.cos(dec)*Math.cos(h))/rad;
 const azimuth=(Math.atan2(Math.sin(h),Math.cos(h)*Math.sin(lat)-Math.tan(dec)*Math.cos(lat))/rad+540)%360;
 return {altitude,azimuth,strength:altitude<=0?0:.2+.45*Math.cos(altitude*rad)};
}
