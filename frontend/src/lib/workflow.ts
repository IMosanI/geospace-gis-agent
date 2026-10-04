import { DEFAULT_QUERY, bufferDistance, queryInput, validateNumericValue, type QueryForm } from "./toolInputs.ts";
export { DEFAULT_QUERY, bufferDistance, polygonMask, queryInput, encodeQueryField, decodeQueryField } from "./toolInputs.ts";
export type { QueryForm } from "./toolInputs.ts";
import { toolRegistry } from "../modules/registry.ts";
import type { Artifact, DataRef, DatasetDescriptor, FeatureCollection, MapData, WorkflowRequest } from "../types";
export const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
export const MAX_FEATURES = 10000;
export function validateUpload(text: string, bytes: number): FeatureCollection {
  if (bytes > MAX_UPLOAD_BYTES) throw new Error("文件超过 5 MiB 上传限制。");
  let data: unknown;
  try {
    data = JSON.parse(text, (_key, value: unknown) => {
      if (typeof value === "number") validateNumericValue(value);
      return value;
    });
  } catch (cause) {
    if (cause instanceof SyntaxError) throw new Error("文件不是有效 JSON。");
    throw cause;
  }
  if (
    !data ||
    typeof data !== "object" ||
    !("type" in data) ||
    data.type !== "FeatureCollection" ||
    !("features" in data) ||
    !Array.isArray(data.features)
  )
    throw new Error("仅接受 GeoJSON FeatureCollection。");
  if (data.features.length > MAX_FEATURES)
    throw new Error("要素数超过 10000 条限制。");
  // Geometry, CRS and topology checks remain authoritative on the server.
  return data as FeatureCollection;
}
export function dataBounds(
  data: MapData,
): [number, number, number, number] | null {
  let west = Infinity,
    south = Infinity,
    east = -Infinity,
    north = -Infinity;
  const visit = (coordinates: unknown): void => {
    if (!Array.isArray(coordinates)) return;
    if (
      typeof coordinates[0] === "number" &&
      typeof coordinates[1] === "number"
    ) {
      if (!Number.isFinite(coordinates[0]) || !Number.isFinite(coordinates[1]))
        return;
      west = Math.min(west, coordinates[0]);
      east = Math.max(east, coordinates[0]);
      south = Math.min(south, coordinates[1]);
      north = Math.max(north, coordinates[1]);
    } else coordinates.forEach(visit);
  };
  const features = data.type === "FeatureCollection" ? data.features : [data];
  for (const feature of features)
    if (feature.geometry && "coordinates" in feature.geometry)
      visit(feature.geometry.coordinates);
  return Number.isFinite(west) ? [west, south, east, north] : null;
}
export function exportPayload(
  payload: unknown,
  name: string,
  json = false,
): void {
  if (payload && typeof payload==='object' && 'type' in payload && (payload.type==='RasterResult'||payload.type==='MapLayout') && 'download_url' in payload) {
    const anchor=document.createElement('a');anchor.href=String(payload.download_url);anchor.download=payload.type==='RasterResult'?'geospace-result.tif':'geospace-map.svg';anchor.click();return;
  }
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(payload, null, 2)], {
      type: json ? "application/json" : "application/geo+json",
    }),
  );
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name + (json ? ".json" : ".geojson");
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}


export type WorkflowForm = {
  name: string;
  sourceId: string;
  targetId: string;
  sourceQuery: QueryForm;
  targetQuery: QueryForm;
  distance: string;
  unit: "km" | "m";
  dissolve: boolean;
};
export const DEFAULT_WORKFLOW: WorkflowForm = {
  name: "设施覆盖筛选",
  sourceId: "",
  targetId: "",
  sourceQuery: { ...DEFAULT_QUERY, field: "category", value: "school" },
  targetQuery: { ...DEFAULT_QUERY, field: "category", value: "hospital" },
  distance: "3",
  unit: "km",
  dissolve: true,
};
export function referenceQuery(source: DataRef, form: QueryForm): Record<string, unknown> {
  const { dataset_id: _id, ...filters } = queryInput(source.id, form);
  return { source, ...filters };
}
export function buildWorkflow(form: WorkflowForm): WorkflowRequest {
  if (!form.sourceId || !form.targetId) throw new Error("请选择来源数据与目标数据。");
  if (!form.name.trim()) throw new Error("请输入流程名称。");
  if (form.name.trim().length > 200) throw new Error("流程名称最多 200 字符。");
  const graph: WorkflowRequest = {
    schema_version: "1.0.0",
    name: form.name.trim(),
    context: { client: "web", crs: "EPSG:4326" },
    nodes: [
      { id: "source_filter", tool_id: "vector.query", input: referenceQuery({kind: "dataset", id: form.sourceId}, form.sourceQuery) },
      { id: "target_filter", tool_id: "vector.query", input: referenceQuery({kind: "dataset", id: form.targetId}, form.targetQuery) },
      { id: "buffer", tool_id: "vector.buffer", input: { source: { node_id: "source_filter" }, distance: bufferDistance(form.distance, form.unit), unit: form.unit, dissolve: form.dissolve } },
      { id: "overlay", tool_id: "vector.intersection", input: { left: { node_id: "target_filter" }, right: { node_id: "buffer" } } },
    ],
    output_node_id: "overlay",
  };
  if (new TextEncoder().encode(JSON.stringify(graph)).length > 128 * 1024)
    throw new Error("流程请求超过 128 KiB 限制。");
  return graph;
}
export function expectedArtifact(toolId: string, artifact: Artifact, bufferMode: "point" | "dataset" = "point"): boolean {
  const definition = toolRegistry.get(toolId);
  return !!definition && definition.acceptArtifact(artifact, {...definition.defaultDraft(), bufferMode});
}
// A shared result gate invalidates pending executions and history-step loads immediately.
export function resultGate() {
  let revision = 0;
  return { next: () => ++revision, current: (token: number) => token === revision };
}
