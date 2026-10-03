import { polygonMask } from "../../lib/toolInputs.ts";
import type { ToolDefinition } from "../types.ts";
import { defaultDraft, requiredSource } from "./shared.ts";

export const intersectionTool: ToolDefinition = {
  id: "vector.intersection", title: "面掩膜相交", category: "矢量", defaultDraft,
  buildInput(draft, datasets) {
    const source = requiredSource(draft.sourceId, datasets);
    const mask = datasets.find(dataset => dataset.id === draft.maskId);
    if (!polygonMask(mask)) throw new Error("请选择 Polygon / MultiPolygon 面掩膜（可为空集）。");
    return {left: {kind: "dataset", id: source.id}, right: {kind: "dataset", id: draft.maskId}};
  },
  acceptArtifact: artifact => artifact.type === "FeatureCollection",
};
