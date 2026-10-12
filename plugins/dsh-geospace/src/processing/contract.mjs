import contract from '../../../../backend/app/browser_vector_contract.json' with { type: 'json' };
export const browserContract = contract;
export function supportsBrowser(tool) {
  return browserContract.tools[tool?.id] === tool?.version;
}
export function engineOptions(tool, serviceImplementations = []) {
  const options = serviceImplementations.map(item => ({ ...item, label: item.id === 'python' ? 'GIS 服务' : item.id === 'qgis' ? 'QGIS 服务' : item.id }));
  if (supportsBrowser(tool)) options.unshift({ id: browserContract.id, available: true, label: '浏览器 · 无需 QGIS', location: 'browser' });
  return options;
}
