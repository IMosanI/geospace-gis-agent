import type { Artifact, DataRef, DatasetDescriptor, FeatureCollection, MapData, WorkflowRequest } from "../types";
export const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
export const MAX_FEATURES = 10000;
function validateNumericValue(value: number): void {
  if (!Number.isFinite(value))
    throw new Error("数据包含非有限数值，不能导入或比较。");
  if (Number.isInteger(value) && !Number.isSafeInteger(value))
    throw new Error(
      "整数超出安全精度范围（±9007199254740991）；请使用字符串 ID 或字符串属性，避免数值舍入。",
    );
}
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
export type QueryForm = {
  bbox: string;
  field: string | null;
  operator: "eq" | "contains" | "gte" | "lte";
  value: string;
  valueType: "string" | "number" | "boolean" | "null";
};
export const DEFAULT_QUERY: QueryForm = {
  bbox: "",
  field: null,
  operator: "eq",
  value: "",
  valueType: "string",
};
// Empty property names are legal; only null means no attribute filter.
export function encodeQueryField(field: string | null): string {
  return field === null ? "" : JSON.stringify(field);
}
export function decodeQueryField(optionValue: string): string | null {
  return optionValue === "" ? null : (JSON.parse(optionValue) as string);
}
export function queryInput(
  dataset_id: string,
  form: QueryForm,
): Record<string, unknown> {
  const input: Record<string, unknown> = { dataset_id };
  if (form.bbox.trim()) {
    const parts = form.bbox.split(",").map((part) => part.trim());
    const bounds = parts.map(Number);
    if (
      parts.length !== 4 ||
      parts.some((part) => !part) ||
      bounds.some((value) => !Number.isFinite(value)) ||
      bounds[0] < -180 ||
      bounds[2] > 180 ||
      bounds[1] < -90 ||
      bounds[3] > 90 ||
      bounds[0] >= bounds[2] ||
      bounds[1] >= bounds[3]
    )
      throw new Error(
        "bbox 须为西,南,东,北的四个有效经纬度，西<东、南<北，范围必须有正面积。",
      );
    input.bbox = bounds;
  }
  if (form.field !== null) {
    let value: string | number | boolean | null = form.value;
    if (form.valueType === "number") {
      if (!form.value.trim() || !Number.isFinite(Number(form.value)))
        throw new Error("比较值须为有限数值。");
      value = Number(form.value);
      validateNumericValue(value);
    } else if (form.valueType === "boolean") {
      if (form.value !== "true" && form.value !== "false")
        throw new Error("布尔比较值须为 true 或 false。");
      value = form.value === "true";
    } else if (form.valueType === "null") value = null;
    if (form.operator === "contains" && typeof value !== "string")
      throw new Error("contains 需要字符串比较值。");
    if (
      (form.operator === "gte" || form.operator === "lte") &&
      typeof value !== "number"
    )
      throw new Error("gte / lte 需要数值比较值。");
    Object.assign(input, { field: form.field, operator: form.operator, value });
  }
  return input;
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
export function bufferDistance(distance: string, unit: "km" | "m"): number {
  const numeric = Number(distance);
  if (!distance.trim() || !Number.isFinite(numeric) || numeric <= 0)
    throw new Error("缓冲距离须为大于 0 的有限数值。");
  if (numeric * (unit === "km" ? 1000 : 1) > 100000)
    throw new Error("缓冲距离最多 100 km。");
  return numeric;
}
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
export function polygonMask(dataset: DatasetDescriptor | undefined): boolean {
  return !!dataset && (dataset.feature_count === 0 || (dataset.geometry_types.length > 0 && dataset.geometry_types.every(type => type === "Polygon" || type === "MultiPolygon")));
}
export function expectedArtifact(toolId: string, artifact: Artifact, bufferMode: "point" | "dataset" = "point"): boolean {
  if (toolId === "data.describe") return artifact.type === "DatasetSummary";
  if (toolId === "vector.query" || toolId === "vector.intersection" || (toolId === "vector.buffer" && bufferMode === "dataset"))
    return artifact.type === "FeatureCollection";
  return toolId === "vector.buffer" && artifact.type === "Feature" && artifact.geometry?.type === "Polygon";
}
// A shared result gate invalidates pending executions and history-step loads immediately.
export function resultGate() {
  let revision = 0;
  return { next: () => ++revision, current: (token: number) => token === revision };
}
