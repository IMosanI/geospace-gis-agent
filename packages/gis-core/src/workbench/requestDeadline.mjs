// Explicit deadlines for connection checks; heavy processing requests keep their existing budgets.
export async function withDeadline(operation, parentSignal, timeoutMs) {
  if (!timeoutMs) return operation(parentSignal);
  if (parentSignal?.aborted) throw parentSignal.reason || new DOMException('Aborted', 'AbortError');
  const controller = new AbortController(); let rejectCancellation, timer;
  const cancelled = new Promise((_, reject) => { rejectCancellation = reject; });
  const abort = () => { const reason = parentSignal.reason || new DOMException('Aborted', 'AbortError'); controller.abort(reason); rejectCancellation(reason); };
  parentSignal?.addEventListener('abort', abort, {once:true});
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => { const error = new DOMException('GIS请求超时，请检查服务后重试。', 'TimeoutError'); controller.abort(error); reject(error); }, timeoutMs);
  });
  try { return await Promise.race([operation(controller.signal), deadline, cancelled]); }
  finally { clearTimeout(timer); parentSignal?.removeEventListener('abort', abort); }
}
