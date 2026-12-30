export function wmsTileTemplate(projectId,layerId,version,style='',epoch=1){
 const params=new URLSearchParams({project_id:projectId,layer_id:layerId,version,style,epoch:String(epoch)});
 return '/api/geospace/wms?'+params+'&z={z}&x={x}&y={y}';
}
export function wmsAttribution(descriptor){
 // Metadata is text, not provider-supplied HTML.
 const escape=value=>String(value).replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
 return descriptor.endpoint.includes('ows.terrestris.de')?'© OpenStreetMap contributors · terrestris':'WMS · '+escape(descriptor.title||descriptor.layer_name);
}

// Only known static HTML is passed to the map engines, never remote metadata.
export function vectorAttribution(descriptor){
 return descriptor?.provenance?.provider==='OpenStreetMap'
   ? '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap contributors · ODbL</a>'
   : undefined;
}
