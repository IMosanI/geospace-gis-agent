import React,{useEffect,useRef,useState} from 'react';
import {api,downloadLayerTiff,type Layer,type Content} from './api.ts';
import {commonCrs} from './crsNames.tsx';

const vector=[
  ['gpkg','GeoPackage','gpkg'],['shapefile','Shapefile 配套文件','zip'],
  ['geojson','GeoJSON','geojson'],['fgb','FlatGeobuf','fgb'],['kml','KML','kml'],['csv','CSV','csv'],
];
const raster=[
  ['gtiff','GeoTIFF','tif'],['cog','云优化 GeoTIFF','tif'],
  ['asc','ASCII Grid','asc'],['png','PNG 图像','png'],
];

type Props={projectId:string;layer:Layer;content:Content;onClose:()=>void};
export function LayerExportDialog({projectId,layer,content,onClose}:Props){
  const dialog=useRef<HTMLDialogElement>(null);
  const pixels=content.kind==='raster', options=pixels?raster:vector;
  const [format,setFormat]=useState(options[0][0]),[crs,setCrs]=useState('');
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);
  const direct=pixels&&format==='gtiff'&&!crs;
  const geographic=format==='geojson'||format==='kml';
  const provenance=content.descriptor?.provenance;
  const overBudget=(provenance?.full_array_conversion_supported??provenance?.full_resolution_analysis_supported)===false;
  useEffect(()=>{
    const node=dialog.current!;
    node.showModal();
    return ()=>node.close();
  },[]);
  async function submit(event:React.FormEvent){
    event.preventDefault();
    if(busy)return;
    setBusy(true);setError('');
    try{
      if(direct){
        downloadLayerTiff(projectId,layer.id,layer.name+'.tif',undefined,layer.resource);
      }else{
        const reply=await api('POST','/v1/projects/'+projectId+'/layers/'+layer.id+'/export',
          {format,...(crs&&!geographic?{target_crs:crs}:{}),expected_resource:layer.resource});
        const bytes=reply.encoding==='base64'?Uint8Array.from(atob(reply.data),c=>c.charCodeAt(0)):JSON.stringify(reply);
        const url=URL.createObjectURL(new Blob([bytes],{type:reply.media_type||'application/geo+json'}));
        const link=document.createElement('a');
        link.href=url;link.download=layer.name+'.'+options.find(([id])=>id===format)![2];
        link.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
      }
      onClose();
    }catch(e:any){setError(e.message);}finally{setBusy(false);}
  }
  return <dialog ref={dialog} aria-label="导出图层" className="gs-project-dialog" onCancel={e=>{e.preventDefault();if(!busy)onClose();}}>
    <form className="gs-project-form" onSubmit={submit}>
      <div className="gs-panel-header"><h2>导出图层</h2><button className="gs-panel-close" type="button" aria-label="关闭导出" disabled={busy} onClick={onClose}>×</button></div>
      <strong>{layer.name}</strong>
      <label>导出格式<select aria-label="导出格式" value={format} disabled={busy} onChange={e=>setFormat(e.target.value)}>
        {options.map(([id,name,ext])=><option key={id} value={id}>{name} (.{ext})</option>)}
      </select></label>
      <label>目标坐标系<select aria-label="目标坐标系" value={geographic?'EPSG:4326':crs} disabled={busy||geographic} onChange={e=>setCrs(e.target.value)}>
        <option value="">保留图层坐标系</option>
        {[...commonCrs,['EPSG:32650','WGS84 / UTM 50N']].map(([code,name])=><option key={code} value={code}>{name}</option>)}
      </select></label>
      {pixels&&<small>{direct?'写入当前图层坐标系并保留原始网格。需要上传时的文件请使用「下载原件」。':overBudget?'超出整图转换上限，请保留当前坐标系直接导出 GeoTIFF，或先裁剪。':format==='png'?'PNG 用于展示，分析请保存为 GeoTIFF。':'需要重投影时使用最近邻，保留离散类别。'}</small>}
      {error&&<p role="alert" className="gs-error">{error}</p>}
      <footer><button type="button" disabled={busy} onClick={onClose}>取消</button><button type="submit" className="gs-primary" disabled={busy||overBudget&&!direct}>{busy?'正在转换…':'导出文件'}</button></footer>
    </form>
  </dialog>;
}
