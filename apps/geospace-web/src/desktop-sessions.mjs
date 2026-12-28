// This is a status view, not a data transport. Only project-scoped read requests
// are made here; labels reported by a native host never become GIS inputs.
const count = n => n == null || (Number.isSafeInteger(n) && n >= 0);
const label = value => typeof value === 'string' && value.length > 0 && value.length <= 160;
function validRow(row) {
  if (!row || !label(row.session_id) || !['qgis','arcgis-pro'].includes(row.host) ||
      !label(row.host_version) || !['unbound','matched','stale'].includes(row.binding_state) ||
      !label(row.updated_at) || !Number.isFinite(Date.parse(row.updated_at))) return false;
  const layer = row.active_layer, view = row.view;
  if (layer != null && (!label(layer.name) || !['vector','raster','other'].includes(layer.kind) ||
      (layer.crs != null && !label(layer.crs)) || !count(layer.feature_count) || !count(layer.selected_count) ||
      !Array.isArray(layer.fields) || !layer.fields.every(f => f && label(f.name) && label(f.type)))) return false;
  return view == null || (label(view.crs) && Array.isArray(view.extent) &&
    view.extent.length === 4 && view.extent.every(Number.isFinite));
}
export async function readDesktopSessions(projectId, signal, fetcher = fetch) {
  if (typeof projectId !== 'string' || !/^[a-z\d-]{1,128}$/i.test(projectId))
    throw new Error('无效的工程标识。');
  const response = await fetcher('/api/geospace/request', {
    method: 'POST', credentials: 'same-origin', cache: 'no-store', signal,
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({method: 'GET', path: '/v1/projects/' + projectId + '/desktop-sessions'})
  });
  if (!response.ok) throw new Error('无法连接当前工程的 GIS 服务。');
  const {status, data} = await response.json();
  if (status === 404) throw new Error('未找到工程或服务尚不支持桌面联动。');
  if (status !== 200 || !Array.isArray(data?.sessions) || !data.sessions.every(validRow)) throw new Error('GIS 服务未返回桌面会话列表。');
  return data.sessions;
}

// A single reader per mounted project. Pausing discards a response already
// in flight, even for transports that resolve after their signal is aborted.
export function createSessionMonitor({
  read, notify, active, delay = 12000, deadline = 8000, later = setTimeout, clear = clearTimeout
}) {
  let timer, request, disposed = false;
  function clearNext() { if (timer !== undefined) clear(timer); timer = undefined; }
  function stop() {
    clearNext();
    if (request) { const previous = request; request = undefined; previous.abort(); }
  }
  function visibility() {
    if (disposed) return;
    if (!active()) {
      stop();
      notify({phase:'paused', sessions:[], busy:false});
    } else refresh();
  }
  function refresh() {
    if (disposed || !active() || request) return;
    clearNext();
    const current = new AbortController();
    request = current;
    notify({busy:true});
    const cutoff = later(() => current.abort(), deadline);
    Promise.resolve().then(() => read(current.signal)).then(sessions => {
      if (request !== current || disposed) return;
      if (current.signal.aborted) throw new Error('桌面会话状态请求超时。');
      notify({phase:'ready', sessions, busy:false, error:null});
    }).catch(() => {
      if (request === current && !disposed)
        notify({phase:'error', sessions:[], busy:false,
          error:current.signal.aborted ? '请求超时，无法确认桌面连接。' : '无法确认连接。请检查工程、GIS 服务和适配器版本后重试。'});
    }).finally(() => {
      clear(cutoff);
      if (request !== current || disposed) return;
      request = undefined;
      if (active()) timer = later(refresh, delay);
    });
  }
  return {refresh, visibility, dispose() { disposed = true; stop(); }};
}
