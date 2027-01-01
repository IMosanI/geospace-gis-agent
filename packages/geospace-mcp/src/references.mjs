const REF_OBJECT_ALLOWED_KEYS = new Set([
  'layer',
  'layer_id',
  'alias',
  'band',
  'label',
  'weight',
  'name',
]);

/**
 * Resolve a layer from project/context by layer_id or layer name.
 */
export function resolveLayer(projectOrContext, selector) {
  const layers = projectOrContext?.layers || [];
  if (!layers.length) {
    throw new Error('Project has no layers');
  }

  let layerId;
  let layerName;
  if (typeof selector === 'string') {
    layerId = selector;
    layerName = selector;
  } else if (selector && typeof selector === 'object') {
    layerId = selector.layer_id;
    layerName = selector.layer;
  }

  if (typeof layerId === 'string' && layerId.trim()) {
    const byId = layers.find(l => l.id === layerId.trim());
    if (byId) return byId;
    if (typeof selector === 'object' && selector.layer_id) {
      const available = layers.slice(0, 20).map(l => `${l.name} (${l.id})`);
      throw new Error(`Layer ID "${layerId}" not found in project. Available layers: ${available.join(', ')}`);
    }
  }

  const query = typeof layerName === 'string' ? layerName.trim() : '';
  if (!query) {
    throw new Error('Either layer_id or layer name is required');
  }

  const exactMatches = layers.filter(l => l.name.trim() === query);
  if (exactMatches.length === 1) return exactMatches[0];
  if (exactMatches.length > 1) {
    throw new Error(
      `Multiple layers match "${query}": ${exactMatches.map(l => l.id).join(', ')}. Specify layer_id explicitly.`
    );
  }

  const folded = query.toLowerCase();
  const ciMatches = layers.filter(l => l.name.trim().toLowerCase() === folded);
  if (ciMatches.length === 1) return ciMatches[0];
  if (ciMatches.length > 1) {
    throw new Error(
      `Multiple layers match "${query}" (case-insensitive): ${ciMatches.map(l => `${l.name} (${l.id})`).join(', ')}. Specify layer_id explicitly.`
    );
  }

  const available = layers.slice(0, 20).map(l => `"${l.name}" [${l.id}]`);
  throw new Error(`Layer "${query}" not found in project. Available: ${available.join(', ')}`);
}

function assertLayerUsableForAnalysis(layer) {
  const kind = layer.kind || layer.resource?.kind;
  if (kind === 'wms' || layer.resource?.kind === 'wms') {
    throw new Error(`Layer "${layer.name}" (${layer.id}) is a display-only WMS layer and cannot be used as analysis input.`);
  }
  if (layer.availability && layer.availability !== 'ready') {
    throw new Error(`Layer "${layer.name}" (${layer.id}) source is unavailable: ${layer.source_error || layer.availability}`);
  }
}

export function hasLayerShorthands(value, depth = 0) {
  if (!value || typeof value !== 'object') return false;
  if (Array.isArray(value)) return value.some(item => hasLayerShorthands(item, depth + 1));
  if (
    depth >= 1 &&
    (typeof value.layer === 'string' || typeof value.layer_id === 'string') &&
    value.kind === undefined &&
    value.id === undefined &&
    Object.keys(value).every(k => REF_OBJECT_ALLOWED_KEYS.has(k))
  ) {
    return true;
  }
  return Object.values(value).some(child => hasLayerShorthands(child, depth + 1));
}

/**
 * Recursively converts { layer: "<name>" } / { layer_id: "<id>" } reference objects
 * inside tool inputs into versioned DataRef/RasterRef objects.
 */
export function resolveToolInputReferences(input, projectOrContext) {
  const resolvedBindings = [];

  function walk(node, depth = 0, path = '') {
    if (Array.isArray(node)) {
      return node.map((item, idx) => walk(item, depth + 1, `${path}[${idx}]`));
    }
    if (!node || typeof node !== 'object') {
      return node;
    }

    const keys = Object.keys(node);
    const isRefShorthand =
      depth >= 1 &&
      (typeof node.layer === 'string' || typeof node.layer_id === 'string') &&
      node.kind === undefined &&
      node.id === undefined &&
      keys.every(k => REF_OBJECT_ALLOWED_KEYS.has(k));

    if (isRefShorthand) {
      const layer = resolveLayer(projectOrContext, {
        layer: node.layer,
        layer_id: node.layer_id,
      });
      assertLayerUsableForAnalysis(layer);
      const ref = {};
      for (const [k, v] of Object.entries(node)) {
        if (k === 'layer' || k === 'layer_id' || k === 'version') continue;
        ref[k] = v;
      }
      ref.kind = layer.resource.kind;
      ref.id = layer.resource.id;
      if (layer.resource.version) ref.version = layer.resource.version;
      resolvedBindings.push({
        path,
        layer_id: layer.id,
        layer_name: layer.name,
        resource: { kind: ref.kind, id: ref.id, ...(ref.version?{version:ref.version}:{}) },
      });
      return ref;
    }

    const out = {};
    for (const [k, v] of Object.entries(node)) {
      out[k] = walk(v, depth + 1, path ? `${path}.${k}` : k);
    }
    return out;
  }

  return {
    resolvedInput: walk(input, 0, ''),
    resolvedBindings,
  };
}

function escapeCsvCell(value) {
  if (value === null || value === undefined) return '';
  const text = typeof value === 'object' ? JSON.stringify(value) : String(value);
  if (/[",\r\n]/.test(text)) {
    return `"${text.replaceAll('"', '""')}"`;
  }
  return text;
}

/**
 * Serialize a GeoSpace report ({ columns, rows }) to UTF-8 BOM CSV for spreadsheet/GIS compatibility.
 */
export function reportToCsv(report) {
  if (!report || !Array.isArray(report.rows)) {
    throw new Error('Artifact does not contain a tabular report');
  }
  const columns =
    Array.isArray(report.columns) && report.columns.length > 0
      ? report.columns
      : report.rows.length > 0
        ? Object.keys(report.rows[0])
        : [];
  if (columns.length === 0) {
    throw new Error('Report has no columns to export');
  }
  const lines = [columns.map(escapeCsvCell).join(',')];
  for (const row of report.rows) {
    lines.push(columns.map(col => escapeCsvCell(row?.[col])).join(','));
  }
  return `\uFEFF${lines.join('\r\n')}\r\n`;
}

/**
 * Compute MapView centered and zoomed to fit WGS84 [west, south, east, north] bounds.
 */
export function computeFitView(bounds, currentView = {}) {
  if (!Array.isArray(bounds) || bounds.length !== 4 || bounds.some(v => typeof v !== 'number' || !Number.isFinite(v))) {
    throw new Error('Layer has no valid WGS84 bounds to fit');
  }
  const [west, south, east, north] = bounds;
  const clampLat = lat => Math.max(-85.05112878, Math.min(85.05112878, lat));
  const mercY = lat => {
    const rad = (clampLat(lat) * Math.PI) / 180;
    return Math.log(Math.tan(Math.PI / 4 + rad / 2));
  };
  const lonSpan = Math.max(Math.abs(east - west), 1e-4);
  const latSpanRad = Math.max(Math.abs(mercY(north) - mercY(south)), 1e-4);
  const zoomLon = Math.log2((360 * 0.7) / lonSpan);
  const zoomLat = Math.log2((2 * Math.PI * 0.7) / latSpanRad);
  const zoom = Math.max(1, Math.min(18, Math.round(Math.min(zoomLon, zoomLat) * 100) / 100));
  const centerLon = Math.max(-180, Math.min(180, Number(((west + east) / 2).toFixed(6))));
  const centerLat = Math.max(-90, Math.min(90, Number(((south + north) / 2).toFixed(6))));
  return {
    ...currentView,
    center: [centerLon, centerLat],
    zoom,
  };
}

/** Arguments rejected before an operation can be dispatched. */
export class ToolInputError extends Error {}

/** Shared CLI and MCP result semantics, including HTTP 200 validation failures. */
export function toolExitCode(data, action) {
  if (data?.valid === false || data?.validation?.valid === false || data?.headless_unsupported || data?.needs_review || data?.export_skipped) return 2;
  if (data?.status === 'failed') return 1;
  if (data?.status === 'cancelled' && !['cancel', 'run_cancel'].includes(action)) return 1;
  return 0;
}

/**
 * Format errors into structured, actionable JSON payloads for AI callers.
 */
export function formatToolError(error) {
  const message = error instanceof Error ? error.message : String(error || 'Unknown GIS error');
  const out = { error: message };
  const statusMatch = /^(?:GIS |GIS export failed \(HTTP )(\d{3})\)?:/.exec(message);
  if (statusMatch) out.status = Number(statusMatch[1]);
  out.error_kind = error instanceof ToolInputError || [400, 422].includes(out.status) ? 'validation' : 'execution';

  if (error?.preflight?.issues?.length) {
    out.preflight_issues = error.preflight.issues;
    const first = error.preflight.issues[0];
    if (first.code === 'validation_error' && first.message) out.error = first.message;
    if (first.hint) out.hint = first.hint;
    else if (first.did_you_mean) out.hint = `Did you mean "${first.did_you_mean}"?`;
    else if (first.suggested_tool) out.hint = `Try ${first.suggested_tool} first.`;
  }

  if (out.hint) {
    return out;
  } else if (out.status === 409 || /revision|changed; reload/i.test(message)) {
    out.hint = 'Concurrent revision conflict. Re-read context or omit revision to let the tool fetch the latest revision automatically.';
  } else if (out.status === 413 && message.includes('/v1/files/uploads')) {
    out.hint = '请在 geospace import 命令末尾加 --chunked，或为 gis_import 设置 use_chunked=true。';
  } else if (out.status === 413 || /exceeds 16 MiB|file exceeds/i.test(message)) {
    out.hint = 'Files over 16 MiB: for GeoTIFF use gis_import(action="file") which auto-uses chunked upload (up to 1 GiB); for large vectors use filter_bounds or feature_offset/feature_limit.';
  } else if (out.status === 422 && /Extra inputs are not permitted/i.test(message)) {
    out.hint = 'Input matched a strict schema rejecting extra fields. Check gis_tools(action="schema", tool_id=...) and ensure DataRef/RasterRef objects contain { kind, id, version } or use { layer: "<name>" }.';
  } else if (/ECONNREFUSED|connection_refused|Unable to connect/i.test(message)) {
    out.hint = 'GIS backend is unreachable. Run gis_status or check --backend-url / Python backend process.';
  } else if (/Earth Engine|earthengine|quota|credentials/i.test(message)) {
    out.hint = 'Check gis_source(action="gee_catalog") for active GEE configuration, EE_PROJECT, and HTTP_PROXY/HTTPS_PROXY if behind a firewall.';
  }
  return out;
}
