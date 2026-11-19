// Resource changes replace one layer; view persistence never recreates sources.
export function mapLayerKey(item,content,projection='') {
 const key=[projection,content.kind,item.resource.kind,item.resource.id,item.resource.version];
 if(content.kind==='raster')key.push(content.preview_url,content.bounds,content.preview_raster_style??null);
 if(content.kind==='wms')key.push(content.connection_revision);
 return JSON.stringify(key);
}
export class StableMapLayers {
 constructor({create,update,attach,detach,dispose,onError=()=>{}}){Object.assign(this,{create,update,attach,detach,dispose,onError});this.records=new Map();this.pending=new Map();this.wanted=new Map();this.closed=false;}
 async sync(items,contents,projection=''){
  if(this.closed)return;
  this.wanted=new Map(items.filter(item=>contents[item.id]).map((item,index)=>[item.id,{item,content:contents[item.id],key:mapLayerKey(item,contents[item.id],projection),order:items.length-index}]));
  for(const [id,record] of this.records){if(!this.wanted.has(id)){this.detach(record.value);this.dispose(record.value);this.records.delete(id);}}
  for(const [id,pending] of this.pending){const next=this.wanted.get(id);if(!next||next.key!==pending.key){pending.abort.abort();this.pending.delete(id);}}
  const jobs=[];
  for(const [id,next] of this.wanted){
   const record=this.records.get(id);
   if(record)this.update(record.value,next.item,next.order);
   if(record?.key===next.key||!next.item.visible)continue;
   let pending=this.pending.get(id);
   if(!pending){
    const abort=new AbortController();pending={key:next.key,abort,promise:null};this.pending.set(id,pending);
    pending.promise=Promise.resolve().then(()=>this.create(next.item,next.content,abort.signal)).then(value=>{
     const latest=this.wanted.get(id);
     if(this.closed||abort.signal.aborted||latest?.key!==next.key){this.dispose(value);return;}
     this.update(value,latest.item,latest.order);
     this.attach(value);const previous=this.records.get(id);
     this.records.set(id,{key:next.key,value});
     if(previous){this.detach(previous.value);this.dispose(previous.value);}
    }).catch(error=>{
     if(this.closed||abort.signal.aborted||this.wanted.get(id)?.key!==next.key)return;
     this.onError(next.item.name+'预览失败：'+(error?.message||'请重试'));throw error;
    }).finally(()=>{if(this.pending.get(id)===pending)this.pending.delete(id);});
   }
   jobs.push(pending.promise);
  }
  await Promise.all(jobs);
 }
 close(){if(this.closed)return;this.closed=true;for(const item of this.pending.values())item.abort.abort();this.pending.clear();this.wanted.clear();for(const record of this.records.values()){this.detach(record.value);this.dispose(record.value);}this.records.clear();}
}
