// Same-user, opt-in QGIS plugin sockets. No remote scripts, expressions or host file paths.
import { createConnection } from 'node:net';
import { homedir } from 'node:os';
import { join, extname, isAbsolute, dirname } from 'node:path';
import { readdir, lstat, writeFile, mkdir } from 'node:fs/promises';
import { resolveLocalPath } from './runtime.mjs';

const sessions = join(homedir(),'.geospace','qgis-mcp');
const sid = /^[0-9a-f]{32}$/;
const str = {type:'string',minLength:1,maxLength:160};
const bool = {type:'boolean'};
const number = {type:'number'};
const layer = {layer_id:{...str,description:'Native QGIS layer ID returned by qgis_layers'}};
const extent = {type:'array',items:number,minItems:4,maxItems:4};
const color = {type:'string',pattern:'^#[a-fA-F0-9]{6}$'};
const object = (properties,required=[])=>({type:'object',properties,required,additionalProperties:false});
const panel = object({...layer,title:str},['layer_id']);
const category = object({value:{type:['number','string']},color,label:str},['value','color']);
const commands = {
  status:['Discover active local QGIS Desktop sessions. Enable GeoSpace → Allow MCP in the connected QGIS plugin. Use returned session and project_id.',{},[],true],
  layers:['Read project layer tree order, IDs, visibility, CRS, fields, selected counts and active layer.',{},[],true],
  select:['Explicitly replace selection using native feature IDs. Empty ids clears selection.',
    {...layer,ids:{type:'array',items:{type:'string',pattern:'^-?[0-9]+$'},maxItems:500}},['layer_id','ids']],
  selection:['Inspect selected feature IDs (up to 500) without transferring features.',layer,['layer_id'],true],
  snapshot:['Publish a fresh QGIS vector or local GeoTIFF snapshot to the bound GeoSpace project. Selection only by default. Explicit selected=false transfers the entire layer.',{...layer,selected:bool},['layer_id']],
  results:['Queue a verified GeoSpace layer for loading into QGIS. Use the GeoSpace layer ID and resource version. Check qgis_layers after loading.',
    {layer_id:str,version:str},['layer_id','version']],
  follow:['Turn automatic loading of newly published spatial results on or off.',{enabled:bool},['enabled']],
  link:['Query viewport link state or set off, drive (broadcast), follow. For follow, query sources after discovery and select an explicit source_id.',
    {mode:{type:'string',enum:['off','drive','follow']},source_id:str},[]],
  zoom:['Zoom to native layer or [xmin,ymin,xmax,ymax] in canvas CRS.',{...layer,extent},[]],
  visibility:['Set native layer visibility.',{...layer,visible:bool},['layer_id','visible']],
  style:['Restyle a vector layer. Use color, field + categories, or copy_from a categorized layer ID. Unmatched values use grey.',
    {...layer,color,field:str,copy_from:str,categories:{type:'array',items:category,minItems:1,maxItems:50}},['layer_id']],
  label:['Use an existing vector field for buffered labels; omit field to disable.',
    {...layer,field:str,color,size:{type:'number',minimum:5,maximum:32}},['layer_id']],
  scene:['Preview a bound GeoSpace scene, then set apply=true with preview revision to import native spatial bookmarks, groups and visibility for matching versioned results, and store history in QGIS project properties. Supply the exact web_url from qgis_status. Does not save the QGIS project file.',{web_url:str,apply:bool,revision:{type:'integer',minimum:1}},['web_url']],
  render:['Return a live QGIS map canvas PNG.',{},[],true],
  layout:['Native editable QGIS print layouts. create with 1–6 panels, dimensions in mm, optional extent in first layer CRS, automatic grid, north arrows, scales and common legend. Use check, preview, open or export on the same name. New files only.',
    {operation:{type:'string',enum:['create','check','preview','open','export']},name:str,
     panels:{type:'array',items:panel,minItems:1,maxItems:6},title:str,source:str,inset:panel,width:number,height:number,
     columns:{type:'integer',minimum:1,maximum:3},legend:bool,grid:bool,north:bool,scale:bool,extent,
     dpi:{type:'integer',enum:[300,600]},output_path:{...str,maxLength:2048,description:'Absolute new PDF/SVG/PNG/QPT file under workspace'}},['operation','name']],
};

async function request(args,signal) {
  if(!sid.test(args.session)) throw Error('Use a session from qgis_status');
  const path=join(sessions,args.session);
  const info=await lstat(path);
  if(!info.isSocket()||info.uid!==process.getuid()) throw Error('Invalid QGIS session socket');
  const payload=JSON.stringify(args)+'\n';
  if(Buffer.byteLength(payload)>65536) throw Error('QGIS request exceeds 64 KiB');
  return new Promise((resolve,reject)=>{
    const socket=createConnection({path,signal});
    const chunks=[];
    let size=0;
    socket.setTimeout(args.action==='status'?2500:85000,()=>socket.destroy(Error('QGIS Desktop timed out')));
    socket.on('connect',()=>socket.write(payload));
    socket.on('error',reject);
    socket.on('data',chunk=>{
      size+=chunk.length;
      if(size>46*1024*1024) socket.destroy(Error('QGIS response too large'));
      else chunks.push(chunk);
    });
    socket.on('end',()=>{
      try {
        const value=JSON.parse(Buffer.concat(chunks).toString());
        if(value.error) throw Error(value.error);
        resolve(value);
      } catch(error){reject(error);}
    });
  });
}

export function desktopTools(allowedRoots){
  return Object.entries(commands).map(([action,[description,params,required,readOnly=false]])=>{
    const discover=action==='status';
    const schema=discover?object({}):object({session:str,project_id:str,...params},['session','project_id',...required]);
    return {name:'qgis_'+action,description,inputSchema:schema,
      annotations:{readOnlyHint:readOnly,destructiveHint:false,idempotentHint:readOnly,openWorldHint:false},
      async execute(args={}, {signal}={}){
        if(discover){
          let files=[];
          try{files=await readdir(sessions);}catch(e){if(e.code!=='ENOENT')throw e;}
          const results=await Promise.allSettled(files.filter(id=>sid.test(id)).map(session=>request({action,session},signal)));
          signal?.throwIfAborted();
          return {data:{sessions:results.filter(r=>r.status==='fulfilled').map(r=>r.value)}};
        }
        if(Object.keys(args).some(k=>!Object.hasOwn(schema.properties,k))||
           schema.required.some(k=>args[k]===undefined)) throw Error('Invalid '+action+' arguments');
        const {output_path,...input}=args;
        let path;
        if(action==='layout'&&input.operation==='export'){
          if(!output_path||!isAbsolute(output_path)) throw Error('Provide absolute output_path');
          path=await resolveLocalPath(output_path,{allowedRoots});
          input.format=extname(path).slice(1).toLowerCase();
          if(!['pdf','png','svg','qpt'].includes(input.format)) throw Error('Expected PDF, SVG, PNG or QPT');
        }
        const {file,...data}=await request({...input,action},signal);
        if(!file) return {data};
        if(!path) return {data:{...data,format:'png'},images:[{mimeType:'image/png',data:file}]};
        const bytes=Buffer.from(file,'base64');
        await mkdir(dirname(path),{recursive:true});
        await writeFile(path,bytes,{flag:'wx',signal});
        return {data:{output_path:path,bytes:bytes.length}};
      }};
  });
}
