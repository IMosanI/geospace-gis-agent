import type { RasterResult,MapLayout } from '../types';
import { assetUrl } from '../lib/api';
export function RasterDetails({artifact}:{artifact:RasterResult}){
 const raster=artifact.raster;
 return <div className="panel-stack"><div className="section-label">栅格成果 <span>{raster.role}</span></div><p>{raster.name} · {raster.width}×{raster.height} · {raster.count}波段</p><p className="muted">{raster.crs} · {raster.version}<br />范围 {raster.bounds.join(', ')} · NoData透明</p><table className="data-table"><thead><tr><th>波段</th><th>尺度/偏移</th><th>有效像元</th><th>最小 / 最大 / 均值</th></tr></thead><tbody>{raster.bands.map(band=><tr key={band.index}><td>{band.index} / {band.name}</td><td>{band.scale} / {band.offset}</td><td>{band.valid_count}</td><td>{band.minimum??'—'} / {band.maximum??'—'} / {band.mean??'—'}</td></tr>)}</tbody></table><p><a href={assetUrl(artifact.download_url)} download>下载GeoTIFF</a> · <a href={assetUrl(artifact.preview.url)} target="_blank" rel="noreferrer">查看重投影PNG预览</a></p><details><summary>计算与来源记录</summary><pre className="json-detail">{JSON.stringify(artifact.metadata,null,2)}</pre></details></div>;
}
export function MapDetails({artifact}:{artifact:MapLayout}){
 return <div className="panel-stack"><div className="section-label">专题图 <span>SVG</span></div><p>{artifact.title} · {artifact.feature_count}要素 · {artifact.projection}</p><a href={assetUrl(artifact.download_url)} download>下载完整SVG / 打印</a><img src={assetUrl(artifact.download_url)} alt={artifact.title} style={{width:'100%',maxHeight:600,objectFit:'contain',background:'#f7f6f0'}}/><details><summary>来源与制图信息</summary><pre className="json-detail">{JSON.stringify(artifact.metadata,null,2)}</pre></details></div>;
}
