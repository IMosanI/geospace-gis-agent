export type Ref = { kind: 'dataset' | 'raster' | 'artifact'; id: string; version: string };
export type Layer = { id: string; name: string; resource: Ref; visible: boolean; style: { color: string; opacity: number; outline: string; width: number; raster?: any | null } };
export type Project = { id: string; name: string; revision: number; layers: Layer[]; view: { center: [number, number]; zoom: number; basemap: 'osm' | 'blank'; crs: string; mode: '2d' | '3d'; bearing: number; pitch: number } };
export type Task = { id: string; status: string; artifact_id?: string; output_layer_id?: string; error?: string; request: { tool_id: string; output_name?: string }; updated_at: string };
export type Tool = { id: string; name: string; description: string; input_schema: any; output_kind: string };
export type Content = { kind: 'vector' | 'raster'; descriptor: any; geojson?: any; preview_url?: string; bounds?: number[] };
import { mapDownloadName } from './toolForm.mjs';

export async function api(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<any> {
  const response = await fetch('/api/geospace/request', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ method, path, ...(body === undefined ? {} : { body }) }), signal });
  const reply = await response.json();
  if (!response.ok || reply.status >= 400) throw new Error(typeof reply.error === 'string' ? reply.error : typeof reply.data?.detail === 'string' ? reply.data.detail : 'GIS 请求失败，请检查服务与参数');
  return reply.encoding === 'base64' ? reply : reply.data;
}
export async function download(path: string, name: string) {
  const result = await api('GET', path);
  const layerPath=/^\/v1\/projects\/([A-Za-z0-9-]+)\/layers\/([A-Za-z0-9-]+)\/content$/.exec(path);
  if(result.kind==='raster'&&result.download_url&&layerPath){const link=document.createElement('a');link.href='/api/geospace/download?project_id='+encodeURIComponent(layerPath[1])+'&layer_id='+encodeURIComponent(layerPath[2]);link.download=name.replace(/[.](json|geojson)$/i,'.tif');link.click();return;}
  let blob: Blob;
  if (result.encoding === 'base64') {
    const data = Uint8Array.from(atob(result.data), c => c.charCodeAt(0));
    blob = new Blob([data], { type: result.media_type });
    if (['image/png', 'image/jpeg', 'image/svg+xml', 'application/pdf', 'image/tiff'].includes(result.media_type?.split(';')[0])) name = mapDownloadName(name, {}, result.media_type);
  } else {
    if (result.download_url) return download(result.download_url, mapDownloadName(name, result));
    const value = result.kind === 'vector' ? result.geojson : result;
    if (value?.type === 'Feature' || value?.type === 'FeatureCollection') name = name.replace(/[.]json$/, '.geojson');
    blob = new Blob([JSON.stringify(value, null, 2)], { type: 'application/geo+json' });
  }
  const url = URL.createObjectURL(blob), a = document.createElement('a');
  a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const names: Record<string, [string, string]> = {
  'db.status':['数据库连接状态','查看当前工程连接是否需要重新启用。'],
  'db.tables':['浏览空间表','查看 PostGIS 空间表及几何类型和坐标系。'],
  'db.table_info':['空间表信息','查看字段、主键、行数和空间范围。'],
  'db.query':['数据库只读查询','使用 SQL 和 PostGIS 函数进行受限查询。'],
  'db.export':['空间表导入地图','筛选空间数据并作为新的地图图层加入工程。'],
  'qgis.run': ['QGIS 通用算法', '从本机工具库选择算法，打开实际参数窗口并保存空间成果。'],
  'raster.index': ['归一化光谱指数', '选择NDVI、NDWI或NDBI，并明确正向和减去的谱段。'],
  'terrain.describe': ['DEM高程概览', '核对高程单位、有效值与地面分辨率。'],
  'terrain.slope': ['DEM坡度', '按真实地面距离计算角度或百分比坡度。'],
  'terrain.aspect': ['DEM坡向', '计算下坡方向：北0°、东90°，平地记为-1。'],
  'terrain.hillshade': ['DEM山体阴影', '设置光照方位、仰角与垂直夸张，可使用多光源。'],
  'vector.buffer': ['缓冲区', '按米或千米建立周边范围，可选择融合重叠区域。'],
  'vector.query': ['空间与属性查询', '按字段条件或地图范围筛选要素。'],
  'vector.intersection': ['区域裁剪', '用多边形区域裁剪另一个矢量图层。'],
  'data.describe': ['矢量数据概览', '查看要素数量、字段、范围和来源。'],
  'raster.describe': ['栅格数据概览', '查看波段、像元大小、范围和坐标系。'],
  'raster.ndvi': ['NDVI植被指数', '选择红光和近红外波段计算植被指数。'],
  'raster.threshold': ['栅格阈值筛选', '按指定阈值选出像元区域。'],
  'raster.clip': ['栅格区域裁剪', '按地理范围裁剪栅格。'],
  'raster.stats': ['波段统计', '统计有效像元的最小值、最大值和均值。'],
  'raster.points': ['栅格转点', '将有效像元转换为带数值的点要素。'],
  'raster.reproject': ['栅格重投影', '将栅格转换到指定坐标参考系。'],
  'insar.describe': ['InSAR成果概览', '核对形变单位、视线方向与参考基准。'],
  'insar.normalize': ['InSAR单位规范化', '按明确的单位和方向约定规范形变成果。'],
  'insar.anomaly': ['InSAR异常区域', '提取超过形变阈值的区域。'],
  'map.compose': ['专题地图', '生成包含标题、图例、比例尺和指北针的SVG地图。'],
  'map.thematic': ['专题地图制图', '按数据字段分级设色或绘制比例符号，设置版式并导出 PNG、SVG、PDF 或 JPEG。'],
  'map.raster': ['栅格地图制图', '设置单波段或 RGB 显示、拉伸与阴影，生成可下载的地图。'],
  'map.capabilities': ['制图能力概览', '查看可用分级方法、投影、配色与离线背景资源。'],
};
export const toolName = (tool: Tool) => names[tool.id]?.[0] || tool.name;
export const toolDescription = (tool: Tool) => names[tool.id]?.[1] || tool.description;
