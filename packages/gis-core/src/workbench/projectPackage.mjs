export const MAX_PROJECT_PACKAGE_BYTES = 2 * 1024 * 1024 * 1024;

export function validateProjectPackage(file) {
  if (!file || !/[.](zip|json)$/i.test(file.name)) throw new Error('请选择 .geospace.zip、.zip 或旧CCB .json 工程');
  if (/[.]json$/i.test(file.name) && file.size>2*1024*1024) throw new Error('旧CCB工程JSON不能超过2MiB');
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
    const response = await fetch(legacy ? '/api/geospace/request' : '/api/geospace/project-package' + query, {
      method: 'POST', body: legacy ? JSON.stringify({method:'POST',path:'/v1/project-packages/legacy',body:{document:JSON.parse(await file.text()),name:effectiveName||file.name.replace(/[.]json$/i,''),request_key:requestKey}}) : file, signal,
      headers: { 'content-type': legacy ? 'application/json' : 'application/zip', 'x-geospace-request-key': requestKey },
    });
    const reply = await response.json();
    if (!response.ok || legacy && reply.status >=400) {
      throw new Error(typeof reply.error === 'string' ? reply.error : typeof reply.data?.detail === 'string' ? reply.data.detail : typeof reply.detail === 'string' ? reply.detail : '打开工程包失败，请重试');
    }
    return legacy ? reply.data ?? reply : reply;
  };
}

export function projectPackageUrl(projectId) {
  return '/api/geospace/project-package?project_id=' + encodeURIComponent(projectId);
}

export function projectPackageFilename(name) {
  let clean = String(name || 'GIS工程').replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').slice(0, 100).replace(/[. ]+$/, '');
  if (/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:[.]|$)/i.test(clean)) clean = '_' + clean;
  return (clean || 'GIS工程') + '.geospace.zip';
}
