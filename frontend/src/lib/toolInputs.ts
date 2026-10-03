import type { DatasetDescriptor } from "../types.ts";
export function validateNumericValue(value: number): void {
  if (!Number.isFinite(value))
    throw new Error("数据包含非有限数值，不能导入或比较。");
  if (Number.isInteger(value) && !Number.isSafeInteger(value))
    throw new Error(
      "整数超出安全精度范围（±9007199254740991）；请使用字符串 ID 或字符串属性，避免数值舍入。",
    );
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
export function bufferDistance(distance: string, unit: "km" | "m"): number {
  const numeric = Number(distance);
  if (!distance.trim() || !Number.isFinite(numeric) || numeric <= 0)
    throw new Error("缓冲距离须为大于 0 的有限数值。");
  if (numeric * (unit === "km" ? 1000 : 1) > 100000)
    throw new Error("缓冲距离最多 100 km。");
  return numeric;
}
export function polygonMask(dataset: DatasetDescriptor | undefined): boolean {
  return !!dataset && (dataset.feature_count === 0 || (dataset.geometry_types.length > 0 && dataset.geometry_types.every(type => type === "Polygon" || type === "MultiPolygon")));
}
