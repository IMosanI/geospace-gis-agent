// Identity includes the resource ID: importing identical bytes creates a new
// resource whose preview/download routes must replace the previous ones.
export function layerContentKey(layer) {
  return JSON.stringify([layer.resource.kind, layer.resource.id, layer.resource.version, layer.style.raster ?? null]);
}

export async function loadLayerContents(project, statuses, cache, keys, fetchContent) {
  const contents = {}, nextKeys = {}, unavailable = {};
  for (const layer of project.layers) {
    const status = statuses.find(value => value.layer_id === layer.id);
    if (status && status.status !== 'ready') { unavailable[layer.id] = status; continue; }
    const key = layerContentKey(layer)+(status?.cache_version===undefined?'':'|'+status.cache_version);
    try {
      contents[layer.id] = cache[layer.id] && keys[layer.id] === key ? cache[layer.id] : await fetchContent(layer);
      nextKeys[layer.id] = key;
    } catch (error) {
      unavailable[layer.id] = {layer_id: layer.id, status: error.status === 409 ? 'version_mismatch' : error.status === 404 ? 'missing' : 'error', reason: error.message};
    }
  }
  return {contents, keys: nextKeys, unavailable};
}
