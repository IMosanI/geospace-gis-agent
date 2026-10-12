import { executeVector } from './vector.mjs';
self.onmessage = ({ data }) => {
  try { self.postMessage({ result: executeVector(data) }); }
  catch (error) { self.postMessage({ error: error instanceof Error ? error.message : '浏览器 GIS 计算失败' }); }
};
