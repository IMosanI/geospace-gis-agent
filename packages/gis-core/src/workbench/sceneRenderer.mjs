import * as T from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {Sky} from 'three/addons/objects/Sky.js';
import {mergeGeometries} from 'three/addons/utils/BufferGeometryUtils.js';
import {solarLight} from './globeTerrain.mjs';
import {readScene} from './sceneAssets.mjs';

function facade(){
 const canvas=document.createElement('canvas');canvas.width=canvas.height=256;
 const ctx=canvas.getContext('2d');
 ctx.fillStyle='#e8eef0';ctx.fillRect(0,0,256,256);
 for(let floor=0;floor<4;floor++){
   ctx.fillStyle='#acb8bf';ctx.fillRect(0,floor*64,256,4);
   for(let col=0;col<4;col++){
     ctx.fillStyle='#56717f';ctx.fillRect(5+64*col,10+64*floor,54,39);
     ctx.fillStyle=(floor+col)%3?'#819eae':'#a7bcc5';
     ctx.fillRect(7+64*col,15+64*floor,50,32);
     ctx.fillStyle='#ccdae2';ctx.fillRect(31+64*col,10+64*floor,2,39);
   }
 }
 const map=new T.CanvasTexture(canvas);
 map.colorSpace=T.SRGBColorSpace;map.anisotropy=4;map.wrapS=map.wrapT=T.RepeatWrapping;
 return map;
}
function buildings(project,contents){
 const group=new T.Group();
 const [lon,lat]=project.view.center;
 let count=0;
 for(const layer of project.layers){
   const ext=layer.style.extrusion;
   if(!layer.visible||!ext?.enabled)continue;
   const pieces=[];
   for(const f of contents[layer.id]?.geojson?.features||[]){
     const g=f.geometry;
     const height=Number(ext.height_mode==='field'?f.properties?.[ext.height_field]:ext.height)*ext.height_scale;
     const base=Number(ext.base_mode==='field'?f.properties?.[ext.base_field]:ext.base)*ext.base_scale;
     const depth=ext.mode==='to_top'?height-base:height;
     if(!Number.isFinite(depth+base)||depth<=0)continue;
     for(const rings of g?.type==='MultiPolygon'?g.coordinates:g?.type==='Polygon'?[g.coordinates]:[]){
       if(count>=10000)break;
       const coords=r=>r.map(([x,y])=>new T.Vector2((x-lon)*111320*Math.cos(lat*Math.PI/180),(y-lat)*110574));
       const shape=new T.Shape(coords(rings[0]));
       shape.holes=rings.slice(1).map(r=>new T.Path(coords(r)));
       const geom=new T.ExtrudeGeometry(shape,{depth,bevelEnabled:false});
       geom.translate(0,0,base);geom.rotateX(-Math.PI/2);
       const uv=geom.attributes.uv;
       const pos=geom.attributes.position,normal=geom.attributes.normal;
       for(let i=0;i<uv.count;i++){
         if(Math.abs(normal.getY(i))>.9)uv.setXY(i,.01,.01);
         else uv.setXY(i,(pos.getX(i)*normal.getZ(i)-pos.getZ(i)*normal.getX(i))/12,pos.getY(i)/14);
       }
       pieces.push(geom);count++;
     }
   }
   if(pieces.length){
     const combined=mergeGeometries(pieces);
     pieces.forEach(g=>g.dispose());
     group.add(new T.Mesh(combined,new T.MeshStandardMaterial({color:new T.Color(layer.style.color).lerp(new T.Color(0xf1f8ff),.42),map:facade(),roughness:.62})));
   }
 }
 group.name=count?'建筑 · '+count+' 栋':'打开模型或点云';
 return group;
}
function dispose(root){
 root.traverse(o=>{
   o.geometry?.dispose();
   for(const m of Array.isArray(o.material)?o.material:[o.material]){
     if(!m)continue;
     for(const value of Object.values(m))if(value?.isTexture)value.dispose();
     m.dispose();
   }
 });
}
export function sceneRenderer(host,project,contents,onName){
 const renderer=new T.WebGLRenderer({antialias:true,alpha:false});
 renderer.setPixelRatio(Math.min(devicePixelRatio,2));
 renderer.shadowMap.enabled=true;
 renderer.shadowMap.type=T.PCFSoftShadowMap;
 renderer.toneMapping=T.ACESFilmicToneMapping;
 host.appendChild(renderer.domElement);
 const scene=new T.Scene(),camera=new T.PerspectiveCamera(40,1,.1,50000);
 const controls=new OrbitControls(camera,renderer.domElement);
 controls.maxPolarAngle=Math.PI*.49;
 const sky=new Sky();sky.scale.setScalar(24000);scene.add(sky);
 const u=sky.material.uniforms;u.turbidity.value=4;u.rayleigh.value=1.8;
 const lamp=new T.DirectionalLight(0xfff1d6,3);
 lamp.castShadow=true;lamp.shadow.mapSize.set(2048,2048);
 Object.assign(lamp.shadow.camera,{left:-960,right:960,top:960,bottom:-960,near:1,far:5000});
 lamp.shadow.camera.updateProjectionMatrix();lamp.shadow.bias=-.00015;lamp.shadow.normalBias=.35;
 const ambient=new T.HemisphereLight(0xcce7ff,0xd6c8bb,.85);
 const floor=new T.Mesh(new T.CircleGeometry(21000,128),new T.MeshStandardMaterial({color:0xb8bcb4,roughness:.94}));
 floor.rotation.x=-Math.PI/2;floor.receiveShadow=true;floor.position.y=-.1;
 const grid=new T.GridHelper(3000,60,0x74858a,0x74858a);
 grid.material.transparent=true;grid.material.opacity=.38;
 scene.add(lamp,ambient,floor,grid);
 const sun=new T.Mesh(new T.SphereGeometry(11,24,16),new T.MeshBasicMaterial({color:0xffc038,toneMapped:false}));
 scene.add(sun);
 const path=new T.Line(new T.BufferGeometry(),new T.LineBasicMaterial({color:0xffc755}));
 scene.add(path);
 let root,disposed=false,pending=0,frame=0,texture;
 const lat=project.view.center[1];
 const draw=()=>{if(!frame&&!disposed)frame=requestAnimationFrame(()=>{frame=0;renderer.render(scene,camera);});};
 controls.addEventListener('change',draw);
 const resize=new ResizeObserver(()=>{
   const w=host.clientWidth,h=host.clientHeight;
   if(!w||!h)return;
   renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();draw();
 });resize.observe(host);
 function reset(){
   camera.position.set(805,780,1060);controls.target.set(0,95,0);controls.update();draw();
 }
 function put(object){
   const box=new T.Box3().setFromObject(object),center=box.getCenter(new T.Vector3()),size=box.getSize(new T.Vector3()).length();
   if(!object.children.length){onName(object.name);reset();return;}
   if(!Number.isFinite(size)||!size)throw Error('模型包围盒无效');
   if(root){scene.remove(root);dispose(root);}
   root=new T.Group();root.add(object);
   object.position.sub(new T.Vector3(center.x,box.min.y,center.z));
   root.scale.setScalar(1080/size);
   root.traverse(o=>{if(o.isMesh){o.castShadow=true;o.receiveShadow=true;}});
   scene.add(root);onName(object.name);reset();
 }
 function direction(day,hour){
   const {azimuth,altitude}=solarLight(lat,day,hour),rad=Math.PI/180;
   return new T.Vector3().setFromSphericalCoords(1,(90-altitude)*rad,(180-azimuth)*rad);
 }
 function update(day,hour,shadows,track,haze){
   const v=direction(day,hour);
   lamp.position.copy(v).multiplyScalar(2300);u.sunPosition.value.copy(v);
   lamp.castShadow=shadows;lamp.intensity=4*Math.max(0,v.y)**.45;
   lamp.color.set(0xffbd79).lerp(new T.Color(0xfff8e8),Math.min(1,Math.max(0,v.y)*2));
   ambient.intensity=v.y>0?1.2:.12;
   renderer.toneMappingExposure=v.y>0?.8:.25;
   scene.fog=haze?new T.FogExp2(0xc5d5df,.00018):null;
   path.visible=track;
   sun.visible=track&&v.y>0;sun.position.copy(v).multiplyScalar(570);
   path.geometry.dispose();
   path.geometry=new T.BufferGeometry().setFromPoints(Array.from({length:145},(_,i)=>direction(day,i/6).multiplyScalar(570)).filter(p=>p.y>=0));
   draw();
 }
 put(buildings(project,contents));
 return {update,reset,
   async open(files){
     const ticket=++pending;
     const result=await readScene(files);
     if(disposed||pending!==ticket){dispose(result);return;}
     put(result);
   },
   async texture(file){
     if(!root)throw Error('请先打开建筑或模型');
     const bitmap=await createImageBitmap(file,{imageOrientation:'flipY'});
     if(disposed){bitmap.close();return;}
     texture?.image.close();texture?.dispose();
     texture=new T.Texture(bitmap);texture.colorSpace=T.SRGBColorSpace;
     texture.wrapS=texture.wrapT=T.RepeatWrapping;texture.needsUpdate=true;
     root.traverse(o=>{if(o.isMesh)for(const m of Array.isArray(o.material)?o.material:[o.material]){
       m.map?.dispose();m.map=texture;m.needsUpdate=true;
     }});draw();
   },
   close(){
     disposed=true;cancelAnimationFrame(frame);resize.disconnect();controls.dispose();
     dispose(scene);texture?.image.close();lamp.shadow.dispose();renderer.dispose();renderer.forceContextLoss();renderer.domElement.remove();
   }};
}
