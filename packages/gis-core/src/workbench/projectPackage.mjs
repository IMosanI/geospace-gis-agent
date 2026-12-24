export const MAX_PROJECT_PACKAGE_BYTES = 2 * 1024 * 1024 * 1024;
export const MAX_QGS_BYTES = 8 * 1024 * 1024;
export const MAX_MAPX_BYTES = 8 * 1024 * 1024;

export function validateProjectPackage(file) {
  if (!file || !/[.](zip|qgz|qgs|aprx|mapx|json)$/i.test(file.name)) throw new Error('请选择 .geospace.zip、.zip、QGIS .qgz/.qgs、ArcGIS .aprx/.mapx 或旧CCB .json 工程');
  if (/[.]json$/i.test(file.name) && file.size > 2 * 1024 * 1024) throw new Error('旧CCB工程JSON不能超过2MiB');
  if (/[.]qgs$/i.test(file.name) && file.size > MAX_QGS_BYTES) throw new Error('QGIS 工程 XML 不能超过 8 MiB');
  if (/[.]mapx$/i.test(file.name) && file.size > MAX_MAPX_BYTES) throw new Error('ArcGIS Pro .mapx 不能超过 8 MiB');
  if (file.size > MAX_PROJECT_PACKAGE_BYTES) throw new Error('工程包不能超过 2 GiB');
}

// Keep a request key for the same File and effective name, including failed retries.
export function createProjectPackageUpload() {
  let previousFile, previousName, requestKey;
  return async (file, name = '', signal) => {
    validateProjectPackage(file);
    const effectiveName = name.trim();
    if (previousFile !== file || previousName !== effectiveName) {
      previousFile = file; previousName = effectiveName; requestKey = crypto.randomUUID();
    }
    const query = effectiveName ? '?name=' + encodeURIComponent(effectiveName) : '';
    const legacy = /[.]json$/i.test(file.name);
    const qgs = /[.]qgs$/i.test(file.name);
    const mapx = /[.]mapx$/i.test(file.name);
    const viaRequest = legacy || qgs || mapx;
    const requestPayload = legacy
      ? { method: 'POST', path: '/v1/project-packages/legacy', body: { document: JSON.parse(await file.text()), name: effectiveName || file.name.replace(/[.]json$/i, ''), request_key: requestKey } }
      : qgs
        ? { method: 'POST', path: '/v1/project-packages/qgis', body: { xml: await file.text(), filename: file.name, ...(effectiveName ? { name: effectiveName } : {}), request_key: requestKey } }
        : mapx
          ? { method: 'POST', path: '/v1/project-packages/arcgis', body: { content: await file.text(), filename: file.name, ...(effectiveName ? { name: effectiveName } : {}), request_key: requestKey } }
          : null;
    const response = await fetch(viaRequest ? '/api/geospace/request' : '/api/geospace/project-package' + query, {
      method: 'POST', body: viaRequest ? JSON.stringify(requestPayload) : file, signal,
      headers: { 'content-type': viaRequest ? 'application/json' : 'application/zip', 'x-geospace-request-key': requestKey },
    });
    const reply = await response.json();
    if (!response.ok || viaRequest && reply.status >= 400) {
      throw new Error(typeof reply.error === 'string' ? reply.error : typeof reply.data?.detail === 'string' ? reply.data.detail : typeof reply.detail === 'string' ? reply.detail : '打开工程包失败，请重试');
    }
    return viaRequest ? reply.data ?? reply : reply;
  };
}

export function projectPackageUrl(projectId, format = 'geospace', modelId = null, modelRevision = null, inputDigest = null) {
  const base = '/api/geospace/project-package?project_id=' + encodeURIComponent(projectId);
  if(format==='research'){
    if(typeof modelId!=='string'||!/^[A-Za-z0-9-]{1,128}$/.test(modelId)||!Number.isSafeInteger(modelRevision)||modelRevision<1||typeof inputDigest!=='string'||!/^[0-9a-f]{64}$/.test(inputDigest))throw new Error('请选择已保存模型');
    return base+'&format=research&model_id='+encodeURIComponent(modelId)+'&include_inputs=true&model_revision='+modelRevision+'&input_digest='+inputDigest;
  }
  return format && format !== 'geospace' ? base + '&format=' + encodeURIComponent(format) : base;
}

export function projectPackageFilename(name, format = 'geospace') {
  let clean = String(name || 'GIS工程').replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').slice(0, 100).replace(/[. ]+$/, '');
  if (/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:[.]|$)/i.test(clean)) clean = '_' + clean;
  const suffix = format === 'research' ? '.research.geospace.zip' : format === 'qgis' ? '.qgis.zip' : format === 'arcgis' ? '.arcgis.zip' : '.geospace.zip';
  return (clean || 'GIS工程') + suffix;
}

export function researchInputIdentity(layers) {
  return JSON.stringify(layers.map(l=>[l.id,l.resource.kind,l.resource.id,l.resource.version])
    .sort((a,b)=>a[0]<b[0]?-1:a[0]>b[0]?1:0));
}
export async function researchInputDigest(identity) {
  const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(identity));
  return [...new Uint8Array(bytes)].map(v=>v.toString(16).padStart(2,'0')).join('');
}
