import contract from '../../../../backend/app/browser_vector_contract.json' with { type: 'json' };
import wasm from '../../../../backend/app/browser_wasm_contract.json' with { type: 'json' };
import raster from '../../../../backend/app/browser_raster_contract.json' with { type: 'json' };
export const browserContract = contract;
export const wasmContract = wasm;
export const rasterContract = raster;
export const browserContracts = [contract, wasm, raster];
export function contractFor(tool) { return typeof tool?.version === 'string' ? browserContracts.find(engine => engine.tools[tool?.id] === tool?.version) : undefined; }
export function sourceSlots(tool) { return browserContracts.find(engine => Object.hasOwn(engine.tools, tool.id))?.slots[tool.id] || []; }
export function supportsBrowser(tool) {
  return Boolean(contractFor(tool));
}
export function engineOptions(tool, serviceImplementations = []) {
  const options = serviceImplementations.filter(item=>item.location!=='browser').map(item => ({ ...item, label: item.id === 'python' ? 'GIS 服务' : item.id === 'qgis' ? 'QGIS 服务' : item.id === 'arcpy' ? 'ArcGIS Pro · ArcPy' : item.id }));
  const engine = contractFor(tool);
  if (engine) options.unshift({ id: engine.id, available: true, label: engine.id === wasm.id ? '浏览器 · WASM' : '浏览器 · 无需 QGIS', location: 'browser' });
  return options;
}
