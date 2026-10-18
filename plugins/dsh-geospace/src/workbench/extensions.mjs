export const EXTENSION_DISABLED_MESSAGE = '此组件已停用，请在 DSH 的 Plugins 页面启用。';
const extensionIds=new Set(['python.gis','data.catalog','data.online','data.stac','data.postgis','vector.analysis','vector.operations','raster.analysis','insar.analysis','map.cartography','terrain.analysis','spectral.analysis','qgis.processing','map.globe','map.wms','publish.geoserver','workflow.models','workspace.packages','workspace.drawing','assistant.gis']);

export function extensionSnapshot(value) {
  return value && Number.isSafeInteger(value.revision) && Array.isArray(value.extensions) && value.extensions.every(item => item && typeof item.id === 'string' && typeof item.enabled === 'boolean') && value.extensions.some(item=>extensionIds.has(item.id)) ? value : null;
}

// Older hosts do not expose this route. Their existing workbench remains available.
export function extensionEnabled(snapshot, id) {
  const valid = extensionSnapshot(snapshot);
  return valid ? valid.extensions.find(item => item.id === id)?.enabled === true : true;
}

export function toolExtensionEnabled(snapshot, tool) {
  if (!extensionSnapshot(snapshot)) return true;
  const owner = snapshot.extensions.find(item => item.id === tool.module_id || item.tool_ids?.includes(tool.id));
  if (owner) return owner.enabled;
  if (tool.id.startsWith('db.')) return extensionEnabled(snapshot, 'data.postgis');
  if (tool.id.startsWith('map.')) return extensionEnabled(snapshot, 'map.cartography');
  if (tool.id === 'qgis.run') return extensionEnabled(snapshot, 'qgis.processing');
  return true;
}

export async function loadExtensionSnapshot(signal) {
  const response = await fetch('/api/geospace/extensions', {signal});
  if (!response?.ok) return null;
  return extensionSnapshot(await response.json());
}
