import type {ResourceRef,LayerRecord,ProjectRecord,TaskRecord,GeoToolSpec,ModelRun,RasterDisplay} from '../contracts.generated.ts';
export type Ref=ResourceRef;
export type Layer=LayerRecord;
export type Project=ProjectRecord;
export type Task=TaskRecord;
export type Tool=GeoToolSpec & {catalog?:{key:string;name:string;description:string;path:string[];defaults?:Record<string,any>;hiddenFields?:string[];requiredFields?:string[]}};
export type Content={kind:'vector'|'raster'|'wms';descriptor:any;connection_revision?:number;geojson?:any;preview_url?:string;preview_raster_style?:RasterDisplay|null;bounds?:number[]};

export type GetResponse<P extends string> =
  P extends '/v1/projects' ? {projects:Project[]} :
  P extends '/v1/tools' ? {tools:Tool[]} :
  P extends `/v1/projects/${string}/tasks` ? {tasks:Task[]} :
  P extends `/v1/projects/${string}/tasks/${string}/diagnostics` ? {task_id:string;attempts:Array<{attempt:number;log:string}>} :
  P extends `/v1/projects/${string}/tasks/${string}/events` ? {events:unknown[]} :
  P extends `/v1/projects/${string}/tasks/${infer Tail}` ? Tail extends `${string}/${string}` ? any : Task :
  P extends `/v1/projects/${string}/model-runs` ? {runs:ModelRun[]} :
  P extends `/v1/projects/${string}/model-runs/${string}` ? ModelRun :
  P extends `/v1/projects/${infer Tail}` ? Tail extends `${string}/${string}` ? any : Project : any;
import { mapDownloadName } from './toolForm.mjs';
import { withDeadline } from './requestDeadline.mjs';

export function api<P extends string>(method:'GET',path:P,body?:unknown,signal?:AbortSignal,timeoutMs?:number):Promise<GetResponse<P>>;
export function api<T=any>(method:string,path:string,body?:unknown,signal?:AbortSignal,timeoutMs?:number):Promise<T>;
export async function api(method: string, path: string, body?: unknown, signal?: AbortSignal, timeoutMs?: number): Promise<any> {
  return withDeadline(async (activeSignal: AbortSignal | undefined) => {
  const response = await fetch('/api/geospace/request', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ method, path, ...(body === undefined ? {} : { body }) }), signal: activeSignal });
  const reply = await response.json();
  if (!response.ok || reply.status >= 400) {
    const issue = reply.data?.issues?.[0]?.message;
    const message = typeof issue === 'string' ? issue : typeof reply.error === 'string' ? reply.error : typeof reply.data?.detail === 'string' ? reply.data.detail : 'GIS 请求失败，请检查服务与参数';
    throw Object.assign(new Error(/^(fetch failed|Failed to fetch)$/i.test(message) ? 'GIS 服务暂时不可用，请检查服务连接后重试。' : message),{status:reply.status>=400?reply.status:response.status});
  }
  return reply.encoding === 'base64' ? reply : reply.data;
  }, signal, timeoutMs);
}
/** Use the host's authenticated streaming response rather than a base64 Blob. */
export function downloadLayerTiff(projectId: string, layerId: string, name: string, variant?: 'original', expected?: Ref) {
  const query = new URLSearchParams({ project_id: projectId, layer_id: layerId });
  if (variant) query.set('variant', variant);
  if (expected) {
    query.set('expected_kind',expected.kind);
    query.set('expected_id',expected.id);
    query.set('expected_version',expected.version);
  }
  const link = document.createElement('a');
  link.href = '/api/geospace/download?' + query;
  link.download = name.replace(/[.](json|geojson)$/i, '.tif');
  link.click();
}

export async function download(path: string, name: string) {
  const result = await api('GET', path);
  const layerPath=/^\/v1\/projects\/([A-Za-z0-9-]+)\/layers\/([A-Za-z0-9-]+)\/content$/.exec(path);
  if(result.kind==='raster'&&result.download_url&&layerPath)return downloadLayerTiff(layerPath[1],layerPath[2],name);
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
