import { DEFAULT_QUERY } from "../../lib/toolInputs.ts";
import type { DatasetDescriptor } from "../../types.ts";
import type { ToolDraft } from "../types.ts";

// Legacy editor fields remain compatible; modules can add their own typed values.
export function defaultDraft(): ToolDraft {
  return {sourceId: "", maskId: "", point: null, distance: "1", unit: "km",
    bufferMode: "point", dissolve: true, query: {...DEFAULT_QUERY}, prompt: ""};
}
export function requiredSource(id: string, datasets: DatasetDescriptor[]) {
  const source = datasets.find(dataset => dataset.id === id);
  if (!source) throw new Error("请选择目录中的来源数据；所选数据可能已移除，请刷新并重选。");
  return source;
}
