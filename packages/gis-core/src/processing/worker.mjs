import { executeVector } from './vector.mjs';
import { executeOperations } from './operations.mjs';
self.onmessage = ({ data }) => {
  try { self.postMessage({ result: ['vector.centroid','vector.dissolve','vector.difference'].includes(data.tool_id) ? executeOperations(data) : executeVector(data) }); }
  catch (error) { self.postMessage({ error: error instanceof Error ? error.message : '浏览器 GIS 计算失败' }); }
};
