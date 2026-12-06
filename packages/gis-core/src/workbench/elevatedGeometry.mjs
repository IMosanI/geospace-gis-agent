import earcut from 'earcut';

const radius=6371008.8, rad=Math.PI/180;
export function worldPosition([lng,lat,z=0],factor=1,base=0,clampBase=false){
  const latitude=lat*rad, longitude=lng*rad, cos=Math.cos(latitude);
  const effectiveZ=clampBase?Math.max(z,base):z;
  const dz=(effectiveZ-base)*factor;
  const scale=1+dz/radius;
  const my=Math.asinh(Math.tan(Math.max(-85.05112878,Math.min(85.05112878,lat))*rad));
  return [(lng+180)/360,(1-my/Math.PI)/2,dz/(2*Math.PI*radius*Math.max(1e-8,cos)),
    scale*Math.sin(longitude)*cos,scale*Math.sin(latitude),scale*Math.cos(longitude)*cos];
}

function localOffset([ax,ay,az=0],[bx,by,bz=0]){
  return [(bx-ax)*rad*radius*Math.cos(ay*rad),(by-ay)*rad*radius,bz-az];
}

function triangleNormal(a,b,c){
  const u=localOffset(a,b),v=localOffset(a,c);
  const nx=u[1]*v[2]-u[2]*v[1],ny=u[2]*v[0]-u[0]*v[2],nz=u[0]*v[1]-u[1]*v[0];
  const len=Math.hypot(nx,ny,nz);
  return len>1e-12?[nx/len,ny/len,nz/len]:[0,0,1];
}

function wallNormal(a,b){
  const [dx,dy]=localOffset(a,b);
  const len=Math.hypot(dx,dy);
  return len>1e-12?[dy/len,-dx/len,0]:[0,0,1];
}

function triangles(rings){
  if(!rings?.length||!rings[0]?.length)return [];
  // Choose the dominant plane of the exterior ring so a vertical face also has area;
  // fall back to the horizontal XY plane (axis 2) when vertices are collinear or tiny.
  const [lon,lat,h=0]=rings[0][0];
  const pts=rings.flat().map(([x,y,z=0])=>[(x-lon)*rad*radius*Math.cos(lat*rad),(y-lat)*rad*radius,z-h]);
  const normal=[0,0,0];
  for(let i=1;i<rings[0].length;i++){
    const a=pts[i-1],b=pts[i];
    for(let k=0;k<3;k++)normal[k]+=a[(k+1)%3]*b[(k+2)%3]-a[(k+2)%3]*b[(k+1)%3];
  }
  const absNormal=normal.map(Math.abs);
  const maxComp=Math.max(...absNormal);
  const axis=maxComp<=1e-12?2:absNormal.indexOf(maxComp);
  const holes=[];let offset=0;
  for(const ring of rings){if(offset)holes.push(offset);offset+=ring.length;}
  return earcut(pts.flatMap(p=>[p[(axis+1)%3],p[(axis+2)%3]]),holes);
}

function numericProperty(properties,field,scale,fallback){
  if(!properties||!field)return fallback;
  const val=Number(properties[field]);
  return Number.isFinite(val)?val*scale:0;
}

function featureExtrusionParams(properties,extrusion){
  const rawBase=extrusion.base_mode==='field'
    ?numericProperty(properties,extrusion.base_field,Number(extrusion.base_scale??1),0)
    :Number(extrusion.base??0);
  const rawHeight=extrusion.height_mode==='field'
    ?numericProperty(properties,extrusion.height_field,Number(extrusion.height_scale??1),0)
    :Number(extrusion.height??50);
  return {rawBase,rawHeight};
}

function extrudedRange(z,ext,sceneBase){
  if(ext.mode==='to_top'){
    const bottom=z+ext.rawBase;
    return [bottom,Math.max(bottom,ext.rawHeight)];
  }
  if(ext.mode==='curtain'){
    const floor=(ext.useSceneBase?sceneBase:0)+ext.rawBase;
    return [floor,Math.max(floor,z)];
  }
  const bottom=z+ext.rawBase;
  return [bottom,bottom+Math.max(0,ext.rawHeight)];
}

export function splitElevated(collection,optionsOrFactor=1){
  const opts=typeof optionsOrFactor==='number'?{factor:optionsOrFactor}:(optionsOrFactor||{});
  const factor=opts.factor??1;
  const base=Number.isFinite(Number(opts.base))?Number(opts.base):0;
  const clampBase=Boolean(opts.clampBase);
  const extrusion=opts.extrusion?.enabled?opts.extrusion:null;

  const positions=[],shades=[],runs=[];
  function append(mode,points,index,{edge=false,curtain=false,normals=null,gradients=null}={}){
    if(!points.length)return;
    const first=positions.length;
    for(let i=0;i<points.length;i++){
      positions.push(points[i]);
      const n=normals?normals[i]:[0,0,1];
      const g=gradients?gradients[i]:1;
      shades.push(n[0],n[1],n[2],g);
    }
    runs.push({mode,index,first,count:points.length,edge,curtain});
  }
  function appendTriangles(points,index,curtain=false,gradients=null){
    if(points.length<3)return;
    const normals=[];
    for(let i=0;i+2<points.length;i+=3){
      const n=triangleNormal(points[i],points[i+1],points[i+2]);
      normals.push(n,n,n);
    }
    while(normals.length<points.length)normals.push([0,0,1]);
    append('TRIANGLES',points,index,{curtain,normals,gradients});
  }
  function appendWalls(ring,rangeAt,index,curtain=false){
    const pts=[],normals=[],gradients=[];
    for(let i=0;i+1<ring.length;i++){
      const a=ring[i],b=ring[i+1];
      const [aBot,aTop]=rangeAt(a), [bBot,bTop]=rangeAt(b);
      if(Math.abs(aTop-aBot)<=1e-6&&Math.abs(bTop-bBot)<=1e-6)continue;
      const p0=[a[0],a[1],aBot], p1=[b[0],b[1],bBot], p2=[b[0],b[1],bTop], p3=[a[0],a[1],aTop];
      const n=wallNormal(a,b);
      pts.push(p0,p1,p2,p0,p2,p3);
      for(let k=0;k<6;k++)normals.push(n);
      gradients.push(0,0,1,0,1,1);
    }
    if(pts.length)append('TRIANGLES',pts,index,{curtain,normals,gradients});
  }
  function visit(g,index,properties){
    if(!g)return null;
    if(g.type==='GeometryCollection'||g.type.startsWith('Multi')){
      const multi=g.type!=='GeometryCollection';
      const children=multi?g.coordinates.map(coordinates=>({type:g.type.slice(5),coordinates})):g.geometries;
      const ground=children.map(child=>visit(child,index,properties)).filter(Boolean);
      if(ground.length===children.length&&multi)return g;
      if(!ground.length)return null;
      return multi?{...g,coordinates:ground.map(child=>child.coordinates)}:{...g,geometries:ground};
    }
    const c=g.coordinates;
    const points=g.type==='Point'?[c]:g.type==='Polygon'?c.flat():c;
    if(!points.some(p=>Number.isFinite(p[2])))return g;

    if(!extrusion){
      if(g.type==='Point')append('POINTS',points,index);
      if(g.type==='LineString')append('LINE_STRIP',points,index);
      if(g.type==='Polygon'){
        appendTriangles(triangles(c).map(i=>points[i]),index);
        for(const ring of c)append('LINE_STRIP',ring,index,{edge:true});
      }
      return null;
    }

    const parsed=featureExtrusionParams(properties,extrusion);
    const ext={mode:extrusion.mode||'upward',useSceneBase:Boolean(extrusion.use_scene_base),...parsed};
    const rangeAt=p=>extrudedRange(p[2]??0,ext,base);
    if(g.type==='Point'){
      const [zBot,zTop]=rangeAt(c);
      const topPt=[c[0],c[1],zTop];
      if(Math.abs(zTop-zBot)>1e-6)append('LINE_STRIP',[[c[0],c[1],zBot],topPt],index,{edge:true});
      append('POINTS',[topPt],index);
      return null;
    }
    if(g.type==='LineString'){
      const topLine=points.map(p=>[p[0],p[1],rangeAt(p)[1]]);
      appendWalls(points,rangeAt,index,true);
      append('LINE_STRIP',topLine,index);
      return null;
    }
    if(g.type==='Polygon'){
      const idx=triangles(c);
      const topPoints=points.map(p=>[p[0],p[1],rangeAt(p)[1]]);
      const botPoints=points.map(p=>[p[0],p[1],rangeAt(p)[0]]);
      const roof=idx.map(i=>topPoints[i]);
      const floor=idx.map(i=>botPoints[i]);
      appendTriangles(floor,index,false,floor.map(()=>0));
      appendTriangles(roof,index,false,roof.map(()=>1));
      for(const ring of c){
        appendWalls(ring,rangeAt,index,false);
        append('LINE_STRIP',ring.map(p=>[p[0],p[1],rangeAt(p)[1]]),index,{edge:true});
      }
    }
    return null;
  }
  const features=collection.features.map((f,i)=>({...f,geometry:visit(f.geometry,i,f.properties)}));
  const mesh={
    ground:runs.length?{...collection,features}:collection,runs,
    origin:[0,0,0,0,0,0],vertices:new Float32Array(positions.length*6),shading:new Float32Array(shades),
    factor:undefined,base:undefined,clampBase:undefined,
    updateHeights(value,nextBase=0,nextClamp=false){
      const targetBase=Number.isFinite(Number(nextBase))?Number(nextBase):0;
      const targetClamp=Boolean(nextClamp);
      if(value===this.factor&&targetBase===this.base&&targetClamp===this.clampBase)return false;
      this.origin=positions.length?worldPosition(positions[0],value,targetBase,targetClamp):[0,0,0,0,0,0];
      for(let i=0;i<positions.length;i++){
        const world=worldPosition(positions[i],value,targetBase,targetClamp);
        for(let j=0;j<6;j++)this.vertices[i*6+j]=world[j]-this.origin[j];
      }
      this.factor=value;
      this.base=targetBase;
      this.clampBase=targetClamp;
      return true;
    }
  };
  mesh.updateHeights(factor,base,clampBase);
  return mesh;
}

// Translate in double precision before uploading, to preserve metre-level detail at high zoom.
export function offsetMatrix(matrix,origin,start){
  const result=Float64Array.from(matrix);
  for(let r=0;r<4;r++)result[12+r]+=matrix[r]*origin[start]+matrix[4+r]*origin[start+1]+matrix[8+r]*origin[start+2];
  return result;
}

export function screenVertex(vertices,i,frame){
  const {flat,globe,mix,width,height}=frame,clip=[];
  for(let r=0;r<4;r++){
    const pos=(m,k)=>m[r]*vertices[i*6+k]+m[4+r]*vertices[i*6+k+1]+m[8+r]*vertices[i*6+k+2]+m[12+r];
    clip.push(pos(flat,0)*(1-mix)+pos(globe,3)*mix);
  }
  if(mix>.999&&frame.plane){
    const h=frame.plane;
    if(dotProduct(h,frame.origin,vertices,i)<0)return null;
  }
  if(clip[3]<=0||Math.abs(clip[2])>clip[3])return null;
  return [(1+clip[0]/clip[3])*width/2,(1-clip[1]/clip[3])*height/2,clip[2]/clip[3]];
}

function dotProduct(h,origin,vertices,i){
  return h[3]+h[0]*(origin[3]+vertices[i*6+3])+h[1]*(origin[4]+vertices[i*6+4])+h[2]*(origin[5]+vertices[i*6+5]);
}

export function hitElevated(mesh,frame,point,style){
  if(!frame)return null;
  let hit=null;
  const accept=(index,depth)=>{if(!hit||depth<hit.depth)hit={index,depth};};
  for(const run of mesh.runs){
    let a,b;
    for(let j=0;j<run.count;j++){
      const p=screenVertex(mesh.vertices,run.first+j,frame);
      if(p){
        if(run.mode==='POINTS'&&Math.hypot(p[0]-point.x,p[1]-point.y)<=Math.max(5,style.point_radius||5))accept(run.index,p[2]);
        if(run.mode==='LINE_STRIP'&&b){
          const dx=p[0]-b[0],dy=p[1]-b[1];
          const t=Math.max(0,Math.min(1,((point.x-b[0])*dx+(point.y-b[1])*dy)/(dx*dx+dy*dy||1)));
          if(Math.hypot(point.x-b[0]-t*dx,point.y-b[1]-t*dy)<=Math.max(4,(style.width??1)/2))accept(run.index,b[2]+t*(p[2]-b[2]));
        }
        if(run.mode==='TRIANGLES'&&j%3===2&&a&&b){
          const cross=(x,y,u,v)=>x*v-y*u;
          const ax=a[0]-p[0],ay=a[1]-p[1],bx=b[0]-p[0],by=b[1]-p[1];
          const x=point.x-p[0],y=point.y-p[1],det=cross(ax,ay,bx,by);
          if(Math.abs(det)>1e-9){
            const u=cross(x,y,bx,by)/det,v=cross(ax,ay,x,y)/det;
            if(u>=0&&v>=0&&u+v<=1)accept(run.index,u*a[2]+v*b[2]+(1-u-v)*p[2]);
          }
        }
      }
      a=b;b=p;
    }
  }
  return hit;
}
