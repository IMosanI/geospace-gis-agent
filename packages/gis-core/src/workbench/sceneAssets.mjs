// Offline import: resolve dependencies exclusively from the user's file selection.
import * as T from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {PLYLoader} from 'three/addons/loaders/PLYLoader.js';
import {XYZLoader} from 'three/addons/loaders/XYZLoader.js';

function points(geometry){
 const colors=!!geometry.attributes.color;
 const size=geometry.attributes.position?.count;
 if(!size||size>3000000)throw Error('点云需包含 1 至 300 万个点');
 return new T.Points(geometry,new T.PointsMaterial({vertexColors:colors,color:colors?0xffffff:0x4be5cf,size:3,sizeAttenuation:false}));
}
function binaryTile(buffer,kind){
 const h=new DataView(buffer);
 const offset=28+h.getUint32(12,true);
 const meta=JSON.parse(new TextDecoder().decode(buffer.slice(28,offset)));
 if(kind==='b3dm')return {glb:buffer.slice(offset+h.getUint32(16,true)+h.getUint32(20,true)+h.getUint32(24,true)),meta};
 const n=meta.POINTS_LENGTH;
 if(!meta.POSITION||!Number.isInteger(n)||n<=0||n>3000000)throw Error('仅支持浮点 POSITION 点瓦片');
 const g=new T.BufferGeometry();
 g.setAttribute('position',new T.BufferAttribute(new Float32Array(buffer,offset+meta.POSITION.byteOffset,n*3),3));
 if(meta.RGB)g.setAttribute('color',new T.BufferAttribute(new Uint8Array(buffer,offset+meta.RGB.byteOffset,n*3),3,true));
 return {cloud:points(g),meta};
}
export async function readScene(files){
 if(!files.length||files.length>1024||files.reduce((n,f)=>n+f.size,0)>256*1024**2)throw Error('一次最多 1024 个文件，合计 256 MiB');
 const paths=new Map(files.map(f=>[f.webkitRelativePath||f.name,f]));
 const urls=new Map();
 function fileFor(path){
   path=decodeURIComponent(path).replace(/^\.\//,'');
   if(paths.has(path))return paths.get(path);
   const choices=files.filter(f=>f.name===path.split('/').pop());
   if(choices.length===1)return choices[0];
   throw Error('找不到唯一的本地资源 '+path);
 }
 const manager=new T.LoadingManager();
 manager.setURLModifier(url=>{
   if(/^(data:|blob:)/.test(url))return url;
   const file=fileFor(url);
   if(!urls.has(file))urls.set(file,URL.createObjectURL(file));
   return urls.get(file);
 });
 const group=new T.Group();
 async function add(file,matrix,tiles){
   const ext=file.name.split('.').pop().toLowerCase();
   const bytes=await file.arrayBuffer();
   const path=file.webkitRelativePath||file.name;
   const folder=path.slice(0,path.lastIndexOf('/')+1);
   let obj,meta={};
   if(['ply','xyz'].includes(ext)){
     const g=ext==='ply'?new PLYLoader().parse(bytes):new XYZLoader().parse(new TextDecoder().decode(bytes));
     obj=g.index?new T.Mesh(g,new T.MeshStandardMaterial({side:T.DoubleSide,vertexColors:!!g.attributes.color})):points(g);
     if(g.index&&!g.attributes.normal)g.computeVertexNormals();
     if(!tiles)obj.rotation.x=-Math.PI/2;
   }else{
     const unpacked=['pnts','b3dm'].includes(ext)?binaryTile(bytes,ext):{glb:bytes};
     meta=unpacked.meta||{};
     obj=unpacked.cloud||(await new GLTFLoader(manager).parseAsync(unpacked.glb,folder)).scene;
     if(tiles&&!unpacked.cloud)obj.rotation.x+=Math.PI/2;
   }
   if(meta.RTC_CENTER)obj.position.add(new T.Vector3(...meta.RTC_CENTER));
   obj.applyMatrix4(matrix);group.add(obj);
 }
 try{
   const manifest=files.find(f=>/^tileset\.json$/i.test(f.name));
   if(manifest){
     const {root}=JSON.parse(await manifest.text());
     const path=manifest.webkitRelativePath||manifest.name,folder=path.slice(0,path.lastIndexOf('/')+1);
     let visited=0;
     async function visit(tile,parent,refine){
       if(++visited>2048)throw Error('瓦片树过大');
       const m=parent.clone();
       if(tile.transform)m.multiply(new T.Matrix4().fromArray(tile.transform));
       const mode=(tile.refine||refine).toUpperCase();
       const children=tile.children||[];
       if(!children.length||mode==='ADD'){
         for(const c of tile.contents||[tile.content]){
           if(!c)continue;
           const uri=c.uri||c.url;
           if(!/\.(glb|gltf|b3dm|pnts)$/i.test(uri))throw Error('当前支持本地 GLB、glTF、B3DM 和 PNTS 瓦片');
           await add(fileFor(folder+uri),m,true);
         }
       }
       for(const child of children)await visit(child,m,mode);
     }
     await visit(root,new T.Matrix4(),'REPLACE');
     // Orient ECEF datasets in a local east/north/up frame.
     const center=new T.Box3().setFromObject(group).getCenter(new T.Vector3());
     if(center.length()>6e6){
       const up=center.clone().normalize(),east=new T.Vector3(-up.y,up.x,0).normalize();
       group.applyMatrix4(new T.Matrix4().makeBasis(east,new T.Vector3().crossVectors(up,east),up).transpose());
     }
     group.rotateOnWorldAxis(new T.Vector3(1,0,0),-Math.PI/2);
   }else{
     const main=files.find(f=>/\.(glb|gltf|ply|xyz|b3dm|pnts)$/i.test(f.name));
     if(!main)throw Error('请选择模型、点云或含 tileset.json 的文件夹');
     await add(main,new T.Matrix4(),false);
   }
   if(!group.children.length)throw Error('场景中没有可显示的几何');
   group.name=manifest?'3D Tiles · '+group.children.length+' 块':files.find(f=>/\.(glb|gltf|ply|xyz|b3dm|pnts)$/i.test(f.name)).name;
   return group;
 }finally{urls.forEach(url=>URL.revokeObjectURL(url));}
}
