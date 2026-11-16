import { browserContract } from './contract.mjs';
/** One disposable Worker per task. Termination also interrupts CPU-bound geometry.
 * @param {string} source
 * @param {unknown} payload
 * @param {{signal?:AbortSignal,timeoutMs?:number,WorkerCtor?:typeof Worker,urlApi?:Pick<typeof URL,'createObjectURL'|'revokeObjectURL'>}} [options]
 */
export function executeInWorker(source, payload, { signal, timeoutMs = browserContract.limits.timeout_ms, WorkerCtor = globalThis.Worker, urlApi = globalThis.URL } = {}) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) { reject(new DOMException('计算已取消', 'AbortError')); return; }
    if (typeof WorkerCtor !== 'function') { reject(new Error('此环境不支持 Web Worker，请选择 GIS 服务')); return; }
    let worker, url, timer, settled = false;
    const cleanup = () => { clearTimeout(timer); signal?.removeEventListener('abort', abort); worker?.terminate(); if (url) urlApi.revokeObjectURL(url); };
    const fail = error => { if (settled) return; settled = true; cleanup(); reject(error); };
    const abort = () => fail(new DOMException('计算已取消', 'AbortError'));
    try {
      url = urlApi.createObjectURL(new Blob([source], { type: 'text/javascript' }));
      worker = new WorkerCtor(url);
      worker.onmessage = event => { if (settled) return; const { result, error } = event.data || {}; if (error || !result) fail(new Error(error || '浏览器引擎返回无效结果')); else { settled = true; cleanup(); resolve(result); } };
      worker.onerror = event => { event.preventDefault?.(); fail(new Error('浏览器计算引擎无法运行，请选择 GIS 服务')); };
      worker.onmessageerror = () => fail(new Error('浏览器结果无法解码'));
      signal?.addEventListener('abort', abort, { once: true });
      timer = setTimeout(() => fail(new Error('浏览器计算超过 30 秒，请选择 GIS 服务')), timeoutMs);
      worker.postMessage(payload);
    } catch (error) { fail(error); }
  });
}
