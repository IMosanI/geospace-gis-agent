// Shared validation for the authenticated Host proxy and model-facing tools.
const id = '[A-Za-z0-9-]{1,128}';
const layerPreviewPath = new RegExp('^/v1/projects/' + id + '/layers/' + id + '/preview[.]png$');
const imageryPath=new RegExp('^/v1/projects/'+id+'/layers/'+id+'/imagery(?:/[a-f0-9]{64}/[0-9]{1,2}/[0-9]{1,7}/[0-9]{1,7}[.]png)?$');
const terrainTilePath = new RegExp('^/v1/projects/' + id + '/layers/' + id + '/terrain/' + id + '/[0-9]{1,2}/[0-9]{1,7}/[0-9]{1,7}[.]png$');
const pipelinePath = new RegExp('^/v1/projects/' + id + '/pipelines/pipe-[A-Za-z0-9-]{1,123}$');
const transientSession = '[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}';
const mapLinkPublish = new RegExp('^/v1/projects/' + id + '/map-links/' + transientSession + '(?:/close)?$');
const patterns = {
  GET: [new RegExp('^/v1/projects/'+id+'/sync/[0-9]{1,12}$'),new RegExp("^/v1/projects/"+id+"/map-state$"),new RegExp('^/v1/projects/' + id + '/(?:desktop-sessions|desktop-completed-outputs|map-links)$'),
    new RegExp('^/v1/projects/' + id + '/assistant-results(?:/' + id + '(?:/preview[.]png|/asset/(?:png|pdf|svg|jpg))?)?$'), new RegExp('^/v1/files/imports/'+id+'/(original|projected)$'),/^\/v1\/providers\/qgis\/status$/,/^\/v1\/providers\/arcpy\/status$/,/^\/v1\/earthengine\/catalog$/,new RegExp('^/v1/projects/'+id+'/gee/scenes$'),new RegExp('^/v1/projects/'+id+'/python/environment$'),
    new RegExp('^/v1/projects/'+id+'/geoserver/connections(/'+id+'/workspaces)?$'),
    new RegExp('^/v1/projects/' + id + '/wms/connections$'),
    new RegExp('^/v1/projects/' + id + '/stac/items$'),
    /^\/v1\/source-adapters$/,
    /^\/v1\/system\/status$/, /^\/health$/, /^\/v1\/formats$/, /^\/v1\/crs\/(EPSG:[0-9]{4,6}|catalog)$/, /^\/v1\/(tools|model-tools|modules|datasets|rasters|resources|providers|implementations)$/,
    /^\/v1\/providers\/qgis\/algorithms(\/[a-z0-9][a-z0-9_]*:[a-z][a-z0-9_]*)?$/,
    new RegExp('^/v1/datasets/' + id + '(/features)?$'),
    new RegExp('^/v1/artifacts/' + id + '(/assets/(?:map[.](?:svg|png|pdf|jpg|tiff)|recipe[.]json))?$'),
    new RegExp('^/v1/rasters/' + id + '(/(preview[.]png|(?:download|original)[.]tif))?$'),
    new RegExp('^/v1/projects(/' + id + ')?$'),
    new RegExp('^/v1/projects/' + id + '/context$'),
    new RegExp('^/v1/projects/' + id + '/pipelines$'), pipelinePath,
    new RegExp('^/v1/projects/' + id + '/(sources|references|resource-status)$'),
    new RegExp('^/v1/projects/' + id + '/models(?:/(?!validate$|import-desktop$|export-desktop$)' + id + ')?$'),
    new RegExp('^/v1/projects/' + id + '/model-runs(/' + id + '(/wait)?)?$'),
    new RegExp('^/v1/projects/' + id + '/connections(/' + id + '/tables)?$'),
    terrainTilePath,imageryPath,
    new RegExp('^/v1/projects/' + id + '/layers/' + id + '/(content|attribute-history|preview[.]png)$'),
    new RegExp('^/v1/projects/' + id + '/tasks(/' + id + '(/(events|diagnostics|wait))?)?$'),
  ],
  POST: [new RegExp('^/v1/projects/'+id+'/library$'),new RegExp("^/v1/projects/"+id+"/(map-command|map-plan|spatial-study|publication)$"),/^\/v1\/figures$/,new RegExp('^/v1/projects/' + id + '/(?:desktop-sessions|map-links)/' + transientSession + '(?:/close)?$'), /^\/v1\/providers\/qgis\/environment$/,new RegExp('^/v1/projects/'+id+'/gee/search$'),new RegExp('^/v1/projects/'+id+'/tasks/'+id+'/confirm-python$'),/^\/v1\/project-packages\/legacy$/,/^\/v1\/project-packages\/qgis$/,/^\/v1\/project-packages\/arcgis$/,
    new RegExp('^/v1/projects/'+id+'/geoserver/connections(/'+id+'/(reconnect|disconnect|workspaces|catalog|publish-shapefile|publish-postgis|remove-layer|map-layers|wms-info))?$'),
    new RegExp('^/v1/projects/' + id + '/wms/connections(/' + id + '/(reconnect|disconnect|layers))?$'),
    new RegExp('^/v1/projects/' + id + '/stac/(search|' + id + '/import)$'),
    new RegExp('^/v1/projects/' + id + '/layers/' + id + '/(scene-analysis|profile|rebind|features|selection|calculate-field|attributes|style-file/(import|export))$'),
    new RegExp('^/v1/projects/' + id + '/browser-raster-(input|results)$'), new RegExp('^/v1/projects/' + id + '/tasks/' + id + '/browser/(claim|input|heartbeat|release|fallback|result)$'),
    new RegExp('^/v1/projects/' + id + '/browser-results$'),
    new RegExp('^/v1/projects/' + id + '/vectors/(search|preview|import)$'),
    new RegExp('^/v1/projects/' + id + '/sources(/' + id + '/import)?$'),
    new RegExp('^/v1/projects/' + id + '/references/resolve$'),
    /^\/v1\/tools\/search$/,
    /^\/v1\/files\/(inspect|import|convert|uploads)$/,
    new RegExp('^/v1/files/uploads/' + id + '/(chunks|inspect|finalize)$'),
    new RegExp('^/v1/datasets/' + id + '/export$'),
    new RegExp('^/v1/rasters/' + id + '/export$'),
    new RegExp('^/v1/artifacts/' + id + '/export$'),
    new RegExp('^/v1/projects/' + id + '/layers/' + id + '/export$'),
    /^\/v1\/datasets$/, /^\/v1\/projects$/,
    new RegExp('^/v1/projects/' + id + '/models(/(validate|import-desktop|export-desktop))?$'),
    new RegExp('^/v1/projects/' + id + '/model-runs(/' + id + '/(cancel|verify))?$'),
    new RegExp('^/v1/projects/' + id + '/(layers|tasks|drawings|pipelines|tool-panel)$'),
    new RegExp('^/v1/projects/' + id + '/tasks/preflight$'),
    new RegExp('^/v1/projects/' + id + '/pipelines/pipe-[A-Za-z0-9-]{1,123}/cancel$'),
    new RegExp('^/v1/projects/' + id + '/tasks/' + id + '/cancel$'),
    new RegExp('^/v1/projects/' + id + '/connections(/' + id + '/(reconnect|disconnect|table-info))?$'),
  ],
  PATCH: [new RegExp('^/v1/projects/' + id + '(/layers/' + id + ')?$'), new RegExp('^/v1/projects/' + id + '/models/' + id + '$')],
  DELETE: [new RegExp('^/v1/projects/' + id + '/models/' + id + '$'),new RegExp('^/v1/projects/' + id + '/layers/' + id + '$'),new RegExp('^/v1/files/uploads/' + id + '$')],
};

export function validateCall(input) {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw new Error('request must be an object');
  if (Object.keys(input).some(k => !['method', 'path', 'body'].includes(k))) throw new Error('unknown request property');
  const method = input.method || 'GET';
  const path = input.path;
  if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//') || path.includes('..') || path.split('?')[0].includes('%') || path.includes(String.fromCharCode(92))) throw new Error('invalid GIS path');
  const url = new URL(path, 'http://gis.invalid');
  if (url.hash || !patterns[method]?.some(p => p.test(url.pathname))) throw new Error('GIS operation is not exposed');
  const allowedQuery = url.pathname.endsWith('/events') ? ['after'] : method === 'DELETE' && url.pathname.startsWith('/v1/projects/') ? ['revision'] : url.pathname.startsWith('/v1/rasters/') && url.pathname.endsWith('/preview.png') ? ['band'] : [];
  const catalog=method==='GET'&&url.pathname==='/v1/crs/catalog';
  const contextPath=method==='GET'&&new RegExp('^/v1/projects/'+id+'/context$').test(url.pathname);
  const waitPath=method==='GET'&&new RegExp('^/v1/projects/'+id+'/(?:tasks|model-runs)/'+id+'/wait$').test(url.pathname);
  for (const [key, value] of url.searchParams) {
    if(method==='GET'&&url.pathname==='/v1/providers/qgis/algorithms'&&key==='refresh'&&value==='true'&&url.searchParams.getAll(key).length===1)continue;
    if (method === 'GET' && terrainTilePath.test(url.pathname)) {
      if (key === 'base' && /^-?\d{1,5}(?:\.\d{1,3})?$/.test(value) && Math.abs(Number(value)) <= 12000 && url.searchParams.getAll(key).length === 1) continue;
      if (key === 'clamp' && /^[01]$/.test(value) && url.searchParams.getAll(key).length === 1) continue;
    }
    if (method === 'GET' && (layerPreviewPath.test(url.pathname)||imageryPath.test(url.pathname)) && key==='pane' && /^p[1-4]$/.test(value) && url.searchParams.getAll(key).length===1) continue;
    if (method === 'GET' && layerPreviewPath.test(url.pathname) && key === 'style' &&
      /^[0-9a-f]{64}$/.test(value) && url.searchParams.getAll(key).length === 1) continue;
    if (method==='GET' && url.pathname.endsWith('/tasks') && ['offset','limit'].includes(key) &&
        /^\d{1,8}$/.test(value) && url.searchParams.getAll(key).length===1 &&
        (key==='limit'?Number(value)>0&&Number(value)<=100:Number(value)<=10000000)) continue;
    if (contextPath && key === 'detail' && ['full', 'summary'].includes(value) && url.searchParams.getAll(key).length === 1) continue;
    if (method === 'GET' && pipelinePath.test(url.pathname) && key === 'wait_seconds' &&
        /^\d{1,2}$/.test(value) && Number(value) <= 60 && url.searchParams.getAll(key).length === 1) continue;
    if (waitPath && key === 'timeout' && /^\d{1,2}$/.test(value) && Number(value) >= 1 && Number(value) <= 60 && url.searchParams.getAll(key).length === 1) continue;
    if(catalog){
      if(!['kind','search','limit','offset'].includes(key)||url.searchParams.getAll(key).length!==1)throw new Error('invalid CRS catalog query');
      if(key==='kind'&&!['geographic','projected'].includes(value)||key==='search'&&(value.length>200||/[\x00-\x1f\x7f]/.test(value))||['limit','offset'].includes(key)&&(!/^\d{1,9}$/.test(value)||key==='limit'&&(Number(value)<1||Number(value)>100)))throw new Error('invalid CRS catalog query');
      continue;
    }
    if (!allowedQuery.includes(key) || !/^\d{1,9}$/.test(value) || url.searchParams.getAll(key).length !== 1) throw new Error('invalid GIS query');
  }
  if (method === 'DELETE' && url.pathname.startsWith('/v1/projects/') && !url.searchParams.has('revision')) throw new Error('revision is required');
  if (method === 'GET' || method === 'DELETE') {
    if (input.body !== undefined) throw new Error('this operation has no body');
  } else if (input.body !== undefined && (!input.body || typeof input.body !== 'object' || Array.isArray(input.body))) {
    throw new Error('GIS body must be an object');
  }
  const encoded = input.body === undefined ? undefined : JSON.stringify(input.body);
  if (method === 'POST' && mapLinkPublish.test(url.pathname)) {
    if (!encoded || Buffer.byteLength(encoded) > (url.pathname.endsWith('/close') ? 512 : 4096)) throw new Error('map-link body is missing or too large');
    if (url.pathname.endsWith('/close') && Object.keys(input.body).length) throw new Error('map-link close accepts only an empty object');
  }
  if (encoded && Buffer.byteLength(encoded) > 24 * 1024 * 1024) throw new Error('GIS request exceeds 24 MiB');
  return { method, path, encoded };
}

export function backendOrigin(value = 'http://127.0.0.1:8768') {
  const url = new URL(value);
  if (url.protocol !== 'http:' || !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname) || url.username || url.password || url.pathname !== '/' || url.search || url.hash) throw new Error('C1 backendUrl must be a plain loopback HTTP origin');
  return url.origin;
}

export function clientFor(value, {beforeCall} = {}) {
  const origin = backendOrigin(value);
  async function reply(input, signal) {
    const call = validateCall(input);
    await beforeCall?.(call, signal);
    const response = await fetch(origin + call.path, {
      method: call.method, body: call.encoded, signal,
      headers: call.encoded ? { 'content-type': 'application/json' } : {}, redirect: 'error',
    });
    const media = response.headers.get('content-type') || 'application/octet-stream';
    if (media.includes('json')) return { status: response.status, data: await response.json(), media_type: media };
    const limit=32*1024*1024;
    if(Number(response.headers.get('content-length'))>limit){await response.body?.cancel();throw new Error('GIS response exceeds 32 MiB; 原影像大于32MiB，请通过图层导出原文件');}
    const reader=response.body?.getReader(),chunks=[];let size=0;
    if(reader){try{for(;;){const item=await reader.read();if(item.done)break;size+=item.value.byteLength;if(size>limit){await reader.cancel();throw new Error('GIS response exceeds 32 MiB');}chunks.push(Buffer.from(item.value));}}finally{reader.releaseLock();}}
    const bytes=Buffer.concat(chunks,size);
    const legendHeader=response.ok&&layerPreviewPath.test(call.path.split('?')[0])
      ? response.headers.get('x-geospace-raster-legend') : null;
    const result={status:response.status,data:bytes.toString('base64'),encoding:'base64',media_type:media};
    if(legendHeader&&legendHeader.length<=1024){
      try{result.raster_legend=JSON.parse(legendHeader);}catch{/* Older services return only the image. */}
    }
    return result;
  }
  async function data(input, signal) {
    const result = await reply(input, signal);
    if (result.status >= 400) throw new Error('GIS ' + result.status + ': ' + JSON.stringify(result.data?.detail || 'request failed').slice(0, 500));
    return result.data;
  }
  async function stream(input,signal){
    const call=validateCall(input);
    if(call.method!=='GET'||!/^\/v1\/rasters\/[A-Za-z0-9-]{1,128}\/(?:download|original)[.]tif$/.test(call.path))throw new Error('Only raster originals can use the GIS download stream');
    await beforeCall?.(call, signal);
    return fetch(origin+call.path,{signal,redirect:'error'});
  }
  return { origin, reply, data, stream, prepare:signal=>beforeCall?.({method:'GET',path:'/v1/extensions'},signal) };
}
