import {writeArrayBuffer} from 'geotiff';

// Synthetic two-band reflectance values on a 30 m grid. No imagery or credentials needed.
export function tutorialImage(){
  const width=96,height=80;
  const values=new Uint16Array(width*height*2);
  for(let y=0;y<height;y++)for(let x=0;x<width;x++){
    const dx=(x-48-8*Math.sin(y/8))/24,dy=(y-40)/32;
    const lake=dx*dx+dy*dy<1 && Math.hypot(x-47,y-34)>6;
    const noise=(13*x+7*y)%23;
    const i=2*(y*width+x);
    values[i]=(lake?810:220)+noise;
    values[i+1]=(lake?210:770)+noise;
  }
  return new Uint8Array(writeArrayBuffer(values,{
    width,height,BitsPerSample:[16,16],SampleFormat:[1,1],SamplesPerPixel:[2],
    PhotometricInterpretation:1,Compression:1,PlanarConfiguration:1,ExtraSamples:[0],
    ModelPixelScale:[30,30,0],ModelTiepoint:[0,0,0,410000,3250000,0],
    GTModelTypeGeoKey:1,GTRasterTypeGeoKey:1,ProjectedCSTypeGeoKey:32650,
    ImageDescription:'Synthetic teaching data: green, SWIR1'
  }));
}

export async function runTutorial(kind,pid,api){
  const water=kind==='water';
  const name=water?'合成影像 · 绿光与短波红外':'合成样点 · 6 个点';
  const base='/v1/projects/'+pid;
  let resource;
  if(water){
    const file=await api('POST','/v1/files/import',{
      filename:'synthetic.tif',name,content_base64:btoa(String.fromCharCode(...tutorialImage()))
    });
    resource=file.resource;
  }else{
    const features=Array.from({length:6},(_,i)=>({type:'Feature',properties:{name:'样点 '+(i+1)},
      geometry:{type:'Point',coordinates:[116.11+(i%3)*0.005,29.22+Math.floor(i/3)*0.005]}}));
    const ds=await api('POST','/v1/datasets',{name,geojson:{type:'FeatureCollection',features}});
    resource={kind:'dataset',id:ds.id,version:ds.version};
  }
  await api('POST',base+'/layers',{name,resource});
  const source={kind:resource.kind,id:resource.id};
  const steps=water?[
    {id:'index',tool_id:'raster.index',input:{source,index:'MNDWI',band_a:1,band_b:2},output_name:'教学 · MNDWI',publish:true},
    {id:'mask',tool_id:'raster.otsu',input:{source:{step:'index'},band:1,bins:256,direction:'above'},output_name:'教学 · 候选水体（合成）',publish:true}
  ]:[
    {id:'buffer',tool_id:'vector.buffer',input:{source,distance:100,unit:'m',dissolve:false},output_name:'教学 · 100 米缓冲区',publish:true}
  ];
  const receipt=await api('POST',base+'/pipelines',{name,request_key:'tutorial-'+kind,steps,wait_seconds:10,use_cache:false});
  if(receipt.status==='failed'||receipt.valid===false)throw new Error(receipt.error||'示例任务校验失败');
  return receipt;
}

// A finished step can publish anywhere in the project's layer order. Select its
// identity, not the first/last layer or a localized display name.
export function tutorialResultLayer(kind, receipt, layers) {
  const step=receipt?.steps?.find(s=>s.id===(kind==='water'?'mask':'buffer') && s.status==='succeeded');
  if(receipt?.status!=='succeeded' || !step?.output_layer_id || !step.artifact_id)return null;
  return layers.find(l=>l.id===step.output_layer_id && l.resource.kind==='artifact' && l.resource.id===step.artifact_id) || null;
}
