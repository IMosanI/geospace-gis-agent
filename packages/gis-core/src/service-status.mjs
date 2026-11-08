import version from '../version.json' with {type:'json'};
export const CORE_VERSION = version.version;
const requiredFeatures = ['projects', 'persistent_tasks', 'model_builder', 'tool_search', 'system_status', 'project_sources', 'project_references'];

export async function probeService(api, signal, {timeoutMs = 5000, clientVersion = CORE_VERSION} = {}) {
  if (signal?.aborted) throw signal.reason || new DOMException('Aborted', 'AbortError');
  const controller = new AbortController(); let timedOut = false, timer;
  let rejectAbort;
  const cancelled = new Promise((_, reject) => { rejectAbort = reject; });
  const abort = () => { const reason = signal.reason || new DOMException('Aborted', 'AbortError'); controller.abort(reason); rejectAbort(reason); };
  signal?.addEventListener('abort', abort, {once: true});
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => { timedOut = true; const error = new DOMException('GIS diagnostic timed out', 'TimeoutError'); controller.abort(error); reject(error); }, timeoutMs);
  });
  const base = {plugin_version: clientVersion, core_version: CORE_VERSION, backend_origin: api.origin, checked_at: new Date().toISOString()};
  try {
    const reply = await Promise.race([api.reply({path:'/v1/system/status'}, controller.signal), deadline, cancelled]);
    if (reply.status === 404) return {...base, state:'upgrade_required', code:'status_not_supported', message:'服务地址可连接，但缺少新版GIS诊断接口。请确认地址并更新GIS服务。'};
    if (reply.status >= 400) return {...base, state:'unavailable', code:'backend_error', message:'GIS服务返回错误（HTTP '+reply.status+'），请检查本机服务日志。'};
    const service = reply.data;
    if (service?.service !== 'geospace-gis' || typeof service.service_version !== 'string') return {...base, state:'incompatible', code:'wrong_service', message:'该地址未返回GeoSpace GIS服务信息，请检查服务地址与端口。'};
    if (service.protocol_version !== 1 || !Array.isArray(service.features) || requiredFeatures.some(feature => !service.features.includes(feature))) return {...base, state:'incompatible', code:'incompatible_protocol', message:'GIS服务与插件协议不兼容，请同时更新GIS服务和插件。', service_version:service.service_version};
    return {...base, state:service.ready === true ? 'ready' : 'degraded', code:service.ready === true ? 'ok' : 'environment_not_ready',
      message:service.ready === true ? 'GIS服务已连接。' : 'GIS服务已启动，但存储或依赖检查未通过，请查看检查结果。', service};
  } catch (error) {
    if (signal?.aborted) throw signal.reason || error;
    const code = timedOut ? 'timeout' : error?.cause?.code === 'ECONNREFUSED' ? 'connection_refused' : 'connection_failed';
    const message = timedOut ? 'GIS服务检查超时，请检查服务是否启动、地址和端口是否正确。' : code === 'connection_refused' ? 'GIS服务未监听该端口，请启动服务或确认地址。' : '无法连接GIS服务，请检查服务是否启动与本机网络。';
    return {...base, state:'unavailable', code, message};
  } finally { clearTimeout(timer); signal?.removeEventListener('abort', abort); }
}
