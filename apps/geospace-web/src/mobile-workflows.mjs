// A camera position is not a field observation. Only explicit input can create one.
export function emptyPoint() {
  return { lon: '', lat: '', source: null, capturedAt: null, provider: null, accuracy: null, altitude: null };
}

export function readCoordinates(point) {
  const values = [point.lon, point.lat].map(raw => {
    const text = raw.trim();
    return /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(text) ? Number(text) : NaN;
  });
  return Math.abs(values[0]) <= 180 && Math.abs(values[1]) <= 90 ? values : null;
}

export function editCoordinate(point, field, value) {
  return {
    ...emptyPoint(), lon: point.lon, lat: point.lat, [field]: value,
    source: 'manual', capturedAt: new Date().toISOString(),
  };
}

export function mapPoint(lon, lat) {
  return {
    ...emptyPoint(), lon: lon.toFixed(6), lat: lat.toFixed(6),
    source: 'map_pick', capturedAt: new Date().toISOString(),
  };
}

export function devicePoint({lon, lat, accuracy, altitude, provider, timestamp}) {
  if (!Number.isFinite(lon) || !Number.isFinite(lat) || Math.abs(lon) > 180 || Math.abs(lat) > 90) {
    throw new Error('定位服务未返回有效的 WGS84 坐标');
  }
  // Older native shells may omit the acquisition time. Never substitute the callback time.
  const observed = new Date(Number.isFinite(timestamp) && timestamp > 0 ? timestamp : NaN);
  return {
    lon: lon.toFixed(6), lat: lat.toFixed(6), source: 'gps',
    capturedAt: Number.isNaN(observed.valueOf()) ? null : observed.toISOString(), provider: provider || null,
    accuracy: Number.isFinite(accuracy) && accuracy >= 0 ? accuracy : null,
    altitude: Number.isFinite(altitude) ? altitude : null,
  };
}

export function recentDeviceFix(point, now = Date.now()) {
  if (!point.capturedAt) return false;
  const age = now - Date.parse(point.capturedAt);
  // Allow a few seconds of device clock skew, not a future acquisition.
  return Number.isFinite(age) && age >= -5000 && age <= 60000;
}

export function needsPointConfirmation(point) {
  return point.source !== 'gps' || !point.capturedAt;
}

export function makeFieldPoint(point, name, category, confirmed) {
  const coordinates = readCoordinates(point);
  if (!coordinates || !point.source) throw new Error('请输入有效的 WGS84 经度 [-180,180] 与纬度 [-90,90]');
  const fromDevice = point.source === 'gps';
  if (needsPointConfirmation(point) && !confirmed) throw new Error('请先确认点位坐标和来源');
  return {
    type: 'Feature',
    geometry: {type: 'Point', coordinates},
    properties: {
      name: name.trim() || '外业定位点', category: category.trim() || 'field_point',
      coordinate_source: point.source, captured_at: point.capturedAt, saved_at: new Date().toISOString(),
      location_provider: fromDevice ? point.provider : null,
      accuracy_m: fromDevice ? point.accuracy : null,
      altitude_m: fromDevice ? point.altitude : null,
    },
  };
}

// Only the authenticated project/layer route may resolve a managed original.
// Non-managed layers can be normalized TIFFs, not the original upload.
export function rasterLinks(projectId, layer, descriptor) {
  if (layer.kind !== 'raster' || layer.availability !== 'ready') return null;
  const p = descriptor?.provenance;
  const uploaded = p?.kind === 'uploaded_file' && !p.package_import;
  const direct = uploaded && p.storage === 'managed_original_tiff';
  const projected = uploaded && p.storage === 'managed_projected_tiff' && p.original_managed === true && p.original_id;
  const url = '/api/geospace/download?' + new URLSearchParams({project_id: projectId, layer_id: layer.id});
  return {
    original: direct || projected ? url + '&variant=original' : null,
    layer: direct && !(p.declared_source_crs===null||p.source_crs_override) ? null : url,
    overBudget: (p?.full_array_conversion_supported ?? p?.full_resolution_analysis_supported) === false,
  };
}

// The service replaces the entire view. Rebase only fields the user actually changed.
export async function saveViewChange(project, partial, patch, reload) {
  let base = project;
  const fields = Object.keys(partial);
  for (let attempt = 0; ; attempt++) {
    try {
      const saved = await patch({revision: base.revision, view: {...base.view, ...partial}});
      // PATCH returns raw layers without the summary's kind and availability.
      return {project: {...base, ...saved, layers: base.layers}, merged: attempt > 0};
    } catch (err) {
      if (err.status !== 409) throw err;
      const latest = await reload();
      if (fields.every(k => latest.view[k] === partial[k])) return {project: latest, merged: true};
      if (attempt > 0 || fields.some(k => latest.view[k] !== project.view[k])) {
        return {project: latest, conflict: true};
      }
      base = latest;
    }
  }
}
