export function geoserverZip(file) {
  if (!file || !/\.zip$/i.test(file.name)) throw new Error('请选择包含 Shapefile 的 ZIP 文件');
  if (!file.size || file.size > 16 * 1024 * 1024) throw new Error('ZIP 文件必须非空且不超过 16 MiB');
  return file;
}

export function geoserverRetry(attempts, action, body) {
  const fingerprint = JSON.stringify(body);
  if (attempts[action]?.fingerprint !== fingerprint) attempts[action] = { fingerprint, key: crypto.randomUUID() };
  return { ...body, request_key: attempts[action].key };
}

export function geoserverComplete(reply) {
  if (reply?.status !== 'complete' || !reply.result) throw new Error(reply?.error || 'GeoServer 操作尚未完成，请使用相同参数重试以核实结果');
  return reply.result;
}
