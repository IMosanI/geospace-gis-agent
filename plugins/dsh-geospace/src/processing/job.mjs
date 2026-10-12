import { browserContract, supportsBrowser } from './contract.mjs';
export function prepareBrowserJob(tool, input, project, contents, name, requestKey) {
  if (!supportsBrowser(tool)) throw new Error('浏览器不支持此工具版本');
  const slots = tool.id === 'vector.intersection' ? ['left', 'right'] : ['source'];
  const sources = {}, collections = {};
  for (const slot of slots) {
    const ref = input[slot] || (slot === 'source' && input.dataset_id ? { kind: 'dataset', id: input.dataset_id } : null);
    const layer = project.layers.find(layer => layer.resource.kind === ref?.kind && layer.resource.id === ref?.id);
    const content = layer && contents[layer.id];
    if (!layer || content?.kind !== 'vector' || !content.geojson || content.descriptor?.feature_count !== content.geojson.features?.length) throw new Error('请等待完整矢量图层加载，或重新选择输入');
    sources[slot] = { layer_id: layer.id, resource: structuredClone(layer.resource) };
    collections[slot] = content.geojson;
  }
  return {
    project_id: project.id,
    computation: structuredClone({ tool_id: tool.id, tool_version: tool.version, input, collections }),
    publication: { request: { request_key: requestKey, tool_id: tool.id, implementation_id: browserContract.id, input: structuredClone(input), output_name: name.trim() },
      tool_version: tool.version, engine_version: browserContract.version, sources },
  };
}
export function draftIdentity(tool, input, project, name) {
  const refs = tool.id === 'vector.intersection' ? [input.left, input.right] : [input.source || { kind: 'dataset', id: input.dataset_id }];
  return JSON.stringify([tool.id, tool.version, input, project.id, name, project.layers.filter(layer => refs.some(ref => ref?.kind === layer.resource.kind && ref?.id === layer.resource.id)).map(layer => [layer.id, layer.resource])]);
}
export function downloadBrowserResult(result, name) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], { type: 'application/geo+json' }));
  const link = document.createElement('a'); link.href = url;
  link.download = (name.trim() || 'GIS成果').replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').replace(/\.(json|geojson)$/i, '') + '.geojson';
  link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
