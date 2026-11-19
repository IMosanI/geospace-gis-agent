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
      if (cache[layer.id] && keys[layer.id] === key) {
        contents[layer.id] = cache[layer.id];
      } else {
        const content = await fetchContent(layer);
        contents[layer.id] = content.kind === 'raster' ? {
          ...content,
          preview_raster_style: Object.hasOwn(content, 'preview_raster_style') ? content.preview_raster_style : layer.style.raster ?? null,
          preview_url: content.preview_style_version ? content.preview_url + '?style=' + content.preview_style_version : content.preview_url,
        } : content;
      }
      nextKeys[layer.id] = key;
    } catch (error) {
      unavailable[layer.id] = {layer_id: layer.id, status: error.status === 409 ? 'version_mismatch' : error.status === 404 ? 'missing' : 'error', reason: error.message};
    }
  }
  return {contents, keys: nextKeys, unavailable};
}
