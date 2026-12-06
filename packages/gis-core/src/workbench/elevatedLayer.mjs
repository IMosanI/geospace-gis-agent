import {offsetMatrix,hitElevated} from './elevatedGeometry.mjs';
import {classifiedColor} from './vectorClassification.mjs';

const vertex=`#version 300 es
layout(location=0) in vec3 xyAltitude;
layout(location=1) in vec3 sphere;
layout(location=2) in vec3 nextXY;
layout(location=3) in vec3 nextSphere;
layout(location=4) in vec2 corner;
layout(location=5) in vec4 shadingAttr;
uniform float transition;
uniform mat4 flatMatrix, globeMatrix;
uniform vec4 horizonPlane;
uniform float originHorizon, lineWidth;
uniform vec2 viewport;
uniform bool stroke;
out float horizon;
out vec3 vNormal;
out float vGradient;
vec4 projectVertex(vec3 flatPos,vec3 globePos){
    return mix(flatMatrix*vec4(flatPos,1.),globeMatrix*vec4(globePos,1.),transition);
}
uniform float diameter;
void main(){
    vec4 a=projectVertex(xyAltitude,sphere);
    gl_Position=a;
    vec3 surface=sphere;
    vNormal=shadingAttr.xyz;
    vGradient=shadingAttr.w;
    if(stroke){
        vec4 b=projectVertex(nextXY,nextSphere);
        const float nearW=0.0001;
        if(a.w<=nearW && b.w<=nearW){
            gl_Position=vec4(2.0,2.0,2.0,1.0);
            horizon=-1.0;
            return;
        }
        vec3 sA=sphere,sB=nextSphere;
        if(a.w<nearW){
            float t=(nearW-a.w)/(b.w-a.w);
            a=mix(a,b,t);sA=mix(sphere,nextSphere,t);
        }else if(b.w<nearW){
            float t=(nearW-b.w)/(a.w-b.w);
            b=mix(b,a,t);sB=mix(nextSphere,sphere,t);
        }
        vec2 delta=(b.xy/b.w-a.xy/a.w)*viewport;
        vec2 normal=vec2(-delta.y,delta.x)/max(length(delta),.0001);
        gl_Position=corner.y>0.?b:a;
        surface=corner.y>0.?sB:sA;
        gl_Position.xy+=corner.x*normal*lineWidth/viewport*gl_Position.w;
    }
    bool checkHorizon=transition>.999 && dot(horizonPlane.xyz,horizonPlane.xyz)>0.;
    horizon=checkHorizon?dot(horizonPlane.xyz,surface)+originHorizon:1.;
    gl_PointSize=diameter;
}`;
const fragment=`#version 300 es
precision highp float;
in float horizon;
in vec3 vNormal;
in float vGradient;
uniform vec4 color;
uniform bool roundPoint;
uniform bool shaded;
uniform bool verticalGradient;
out vec4 pixel;
void main(){
    if(horizon<0.)discard;
    if(roundPoint && length(gl_PointCoord-.5)>.5)discard;
    vec3 rgb=color.rgb;
    if(shaded){
        vec3 n=length(vNormal)>0.001?normalize(vNormal):vec3(0.,0.,1.);
        float ndotl=abs(dot(n,normalize(vec3(0.45,-0.35,0.82))));
        float light=0.62+0.38*ndotl;
        if(verticalGradient)light*=mix(0.76,1.0,clamp(vGradient,0.,1.));
        rgb=min(rgb*light,vec3(1.));
    }
    pixel=vec4(rgb*color.a,color.a);
}`;
function programFor(gl){
  const program=gl.createProgram();
  for(const [type,source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
    const shader=gl.createShader(type);gl.shaderSource(shader,source);gl.compileShader(shader);
    if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS)){
      const error=gl.getShaderInfoLog(shader);gl.deleteShader(shader);gl.deleteProgram(program);
      throw new Error('三维要素着色器编译失败 '+error);
    }
    gl.attachShader(program,shader);gl.deleteShader(shader);
  }
  gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS)){
    const error=gl.getProgramInfoLog(program);gl.deleteProgram(program);throw new Error('三维要素着色器加载失败 '+error);
  }
  return program;
}
function parseHexColor(hex,fallback=0xc98a45){
  if(typeof hex==='string'&&/^#[0-9a-fA-F]{6}$/.test(hex))return parseInt(hex.slice(1),16);
  return fallback;
}
export function elevationLayer(id,initialMesh,features){
  let mesh=initialMesh,meshDirty=false;
  return {id,type:'custom',renderingMode:'3d',selected:new Set(),exaggeration:initialMesh.factor,
    elevationBase:initialMesh.base??0,clampBase:Boolean(initialMesh.clampBase),
    replaceMesh(nextMesh){
      mesh=nextMesh;
      meshDirty=true;
      this.map?.triggerRepaint?.();
    },
    onAdd(map,gl){
      this.map=map;this.program=programFor(gl);
      this.uniform=Object.fromEntries(['flatMatrix','globeMatrix','transition','diameter','color','roundPoint','stroke','lineWidth','viewport','horizonPlane','originHorizon','shaded','verticalGradient'].map(k=>[k,gl.getUniformLocation(this.program,k)]));
      this.vao=gl.createVertexArray();gl.bindVertexArray(this.vao);
      this.buffer=gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER,this.buffer);gl.bufferData(gl.ARRAY_BUFFER,mesh.vertices,gl.STATIC_DRAW);
      for(const [slot,offset] of [[0,0],[1,12]]){gl.enableVertexAttribArray(slot);gl.vertexAttribPointer(slot,3,gl.FLOAT,false,24,offset);}
      this.shadingBuffer=gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER,this.shadingBuffer);gl.bufferData(gl.ARRAY_BUFFER,mesh.shading,gl.STATIC_DRAW);
      gl.enableVertexAttribArray(5);gl.vertexAttribPointer(5,4,gl.FLOAT,false,16,0);
      this.lineVAO=gl.createVertexArray();gl.bindVertexArray(this.lineVAO);
      for(let slot=0;slot<4;slot++){gl.enableVertexAttribArray(slot);gl.vertexAttribDivisor(slot,1);}
      this.corners=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,this.corners);
      gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,0,1,0,-1,1,1,1]),gl.STATIC_DRAW);
      gl.enableVertexAttribArray(4);gl.vertexAttribPointer(4,2,gl.FLOAT,false,0,0);
      gl.disableVertexAttribArray(5);gl.vertexAttrib4f(5,0,0,1,1);
      gl.bindVertexArray(null);
    },
    render(gl,{defaultProjectionData:d}){
      if(!this.item?.visible||!this.item.style.opacity||!mesh.runs.length){this.frame=null;return;}
      if(meshDirty){
        meshDirty=false;
        mesh.updateHeights(this.exaggeration,this.elevationBase,this.clampBase);
        gl.bindBuffer(gl.ARRAY_BUFFER,this.buffer);gl.bufferData(gl.ARRAY_BUFFER,mesh.vertices,gl.STATIC_DRAW);
        gl.bindBuffer(gl.ARRAY_BUFFER,this.shadingBuffer);gl.bufferData(gl.ARRAY_BUFFER,mesh.shading,gl.STATIC_DRAW);
      }else if(mesh.updateHeights(this.exaggeration,this.elevationBase,this.clampBase)){
        gl.bindBuffer(gl.ARRAY_BUFFER,this.buffer);gl.bufferSubData(gl.ARRAY_BUFFER,0,mesh.vertices);
      }
      const style=this.item.style,u=this.uniform,canvas=this.map.getCanvas();
      this.frame={flat:offsetMatrix(d.fallbackMatrix,mesh.origin,0),globe:offsetMatrix(d.mainMatrix,mesh.origin,3),mix:d.projectionTransition,width:canvas.clientWidth,height:canvas.clientHeight};
      gl.useProgram(this.program);
      gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);gl.disable(gl.CULL_FACE);
      gl.enable(gl.BLEND);gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
      gl.uniformMatrix4fv(u.flatMatrix,false,new Float32Array(this.frame.flat));
      gl.uniformMatrix4fv(u.globeMatrix,false,new Float32Array(this.frame.globe));
      gl.uniform1f(u.transition,this.frame.mix);
      const plane=d.clippingPlane||[0,0,0,1];
      this.frame.plane=plane;this.frame.origin=mesh.origin;
      gl.uniform4fv(u.horizonPlane,plane);
      gl.uniform1f(u.originHorizon,plane[3]+plane[0]*mesh.origin[3]+plane[1]*mesh.origin[4]+plane[2]*mesh.origin[5]);
      gl.uniform2f(u.viewport,gl.drawingBufferWidth,gl.drawingBufferHeight);
      gl.uniform1i(u.verticalGradient,style.extrusion?.vertical_gradient===false?0:1);

      const drawRun=(run,depthOnly=false)=>{
        const selected=this.selected.has(run.index),isPoint=run.mode==='POINTS',isLine=run.mode==='LINE_STRIP';
        const thematic=this.model&&classifiedColor(this.model,features[run.index]?.properties?.[this.model.field]);
        const hex=selected?'#38bdf8':run.edge?style.outline:isPoint?(style.point_color||thematic||style.color):isLine?(thematic||style.line_color||style.outline):(thematic||style.color);
        const rgb=parseHexColor(hex);
        const alpha=run.curtain?style.opacity*0.55:style.opacity;
        gl.uniform4f(u.color,(rgb>>16)/255,((rgb>>8)&255)/255,(rgb&255)/255,alpha);
        gl.uniform1i(u.roundPoint,isPoint?1:0);
        gl.uniform1f(u.diameter,((style.point_radius??5)+(selected?2:0))*2*this.map.getPixelRatio());
        gl.uniform1i(u.stroke,isLine?1:0);
        gl.uniform1i(u.shaded,run.mode==='TRIANGLES'&&!depthOnly?1:0);
        if(isLine){
          if(!style.width||run.count<2)return;
          gl.bindVertexArray(this.lineVAO);gl.bindBuffer(gl.ARRAY_BUFFER,this.buffer);
          for(let slot=0;slot<4;slot++)gl.vertexAttribPointer(slot,3,gl.FLOAT,false,24,run.first*24+slot*12);
          gl.uniform1f(u.lineWidth,style.width*this.map.getPixelRatio());
          gl.drawArraysInstanced(gl.TRIANGLE_STRIP,0,4,run.count-1);
        }else{
          gl.bindVertexArray(this.vao);gl.drawArrays(gl[run.mode],run.first,run.count);
        }
      };

      const triRuns=mesh.runs.filter(r=>r.mode==='TRIANGLES');
      const otherRuns=mesh.runs.filter(r=>r.mode!=='TRIANGLES');
      if(triRuns.length){
        gl.enable(gl.POLYGON_OFFSET_FILL);gl.polygonOffset(1.0,1.0);
        const needsDepthPrepass=style.opacity<0.999||triRuns.some(r=>r.curtain);
        if(needsDepthPrepass){
          gl.colorMask(false,false,false,false);gl.depthMask(true);
          for(const run of triRuns)drawRun(run,true);
          gl.colorMask(true,true,true,true);gl.depthMask(false);gl.depthFunc(gl.LEQUAL);
        }else{
          gl.depthMask(true);
        }
        for(const run of triRuns)drawRun(run,false);
        gl.depthMask(true);
        gl.disable(gl.POLYGON_OFFSET_FILL);
      }
      for(const run of otherRuns)drawRun(run,false);
      gl.bindVertexArray(null);
    },
    pick(point){return this.item?.visible&&this.item.style.opacity?hitElevated(mesh,this.frame,point,this.item.style):null;},
    onRemove(map,gl){gl.deleteBuffer(this.buffer);gl.deleteBuffer(this.shadingBuffer);gl.deleteBuffer(this.corners);gl.deleteVertexArray(this.vao);gl.deleteVertexArray(this.lineVAO);gl.deleteProgram(this.program);this.frame=null;}
  };
}
