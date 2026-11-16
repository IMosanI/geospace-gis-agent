import { executeVector } from './vector.mjs';
import { executeOperations } from './operations.mjs';
import { executeSpatialSelection } from './spatial-selection.mjs';
self.onmessage = ({ data }) => {
  try { self.postMessage({ result: data.kind==='spatial-selection' ? executeSpatialSelection(data) : ['vector.centroid','vector.dissolve','vector.difference'].includes(data.tool_id) ? executeOperations(data) : executeVector(data) }); }
  catch (error) { self.postMessage({ error: error instanceof Error ? error.message : '浏览器 GIS 计算失败' }); }
};
