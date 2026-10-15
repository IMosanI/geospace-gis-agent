export const MAX_PROJECT_PACKAGE_BYTES = 2 * 1024 * 1024 * 1024;

export function validateProjectPackage(file) {
  if (!file || !/[.]zip$/i.test(file.name)) throw new Error('请选择 .geospace.zip 或 .zip 工程包');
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
    const response = await fetch('/api/geospace/project-package' + query, {
      method: 'POST', body: file, signal,
      headers: { 'content-type': 'application/zip', 'x-geospace-request-key': requestKey },
    });
    const reply = await response.json();
    if (!response.ok) {
      throw new Error(typeof reply.error === 'string' ? reply.error : typeof reply.detail === 'string' ? reply.detail : '打开工程包失败，请重试');
    }
    return reply;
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
