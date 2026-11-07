export type Ref = { kind: 'dataset' | 'raster' | 'artifact' | 'wms'; id: string; version: string };
export type Layer = { id: string; name: string; resource: Ref; visible: boolean; style: { color: string; opacity: number; outline: string; width: number; raster?: any | null; wms?:any|null; classification?:any|null; line_color?:string|null; point_color?:string|null; point_radius?:number } };
export type Project = { id: string; name: string; revision: number; layers: Layer[]; view: { center: [number, number]; zoom: number; basemap: 'osm' | 'blank'; crs: string; mode: '2d' | '3d'; bearing: number; pitch: number } };
export type Task = { execution?:any;model_run_id?:string|null; id: string; status: string; artifact_id?: string; output_layer_id?: string; error?: string; request: { tool_id: string; output_name?: string;input?:any }; updated_at: string };
export type Tool = { id: string; version: string; name: string; description: string; input_schema: any; output_kind: string; catalog?: {key:string;name:string;description:string;path:string[];defaults?:Record<string,any>;hiddenFields?:string[];requiredFields?:string[]}; localizations?: Record<string, { name: string; description: string; aliases: string[] }> };
export type Content = { kind: 'vector' | 'raster' | 'wms'; descriptor: any; connection_revision?:number; geojson?: any; preview_url?: string; bounds?: number[] };
import { mapDownloadName } from './toolForm.mjs';
import { withDeadline } from './requestDeadline.mjs';

export async function api(method: string, path: string, body?: unknown, signal?: AbortSignal, timeoutMs?: number): Promise<any> {
  return withDeadline(async (activeSignal: AbortSignal | undefined) => {
  const response = await fetch('/api/geospace/request', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ method, path, ...(body === undefined ? {} : { body }) }), signal: activeSignal });
  const reply = await response.json();
  if (!response.ok || reply.status >= 400) {
    const message = typeof reply.error === 'string' ? reply.error : typeof reply.data?.detail === 'string' ? reply.data.detail : 'GIS 请求失败，请检查服务与参数';
    throw Object.assign(new Error(/^(fetch failed|Failed to fetch)$/i.test(message) ? 'GIS 服务暂时不可用，请检查服务连接后重试。' : message),{status:reply.status>=400?reply.status:response.status});
  }
  return reply.encoding === 'base64' ? reply : reply.data;
  }, signal, timeoutMs);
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

export const toolName = (tool: Tool) => tool.catalog?.name || tool.localizations?.['zh-CN']?.name || tool.name;
export const toolDescription = (tool: Tool) => tool.catalog?.description || tool.localizations?.['zh-CN']?.description || tool.description;
