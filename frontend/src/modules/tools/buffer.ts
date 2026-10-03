import { bufferDistance } from "../../lib/toolInputs.ts";
import type { ToolDefinition } from "../types.ts";
import { defaultDraft, requiredSource } from "./shared.ts";

export const bufferTool: ToolDefinition = {
  id: "vector.buffer", title: "缓冲区", category: "矢量", defaultDraft,
  buildInput(draft, datasets) {
    const distance = bufferDistance(draft.distance, draft.unit);
    if (draft.bufferMode === "point") {
      if (!draft.point) throw new Error("请先在地图上选择中心点。");
      const [longitude, latitude] = draft.point;
      if (!Number.isFinite(longitude) || !Number.isFinite(latitude) || longitude < -180 || longitude > 180 || latitude < -90 || latitude > 90)
        throw new Error("中心点须为有效经纬度，经度范围 ±180°，纬度范围 ±90°。");
      return {geometry: {type: "Point", coordinates: [...draft.point]}, distance, unit: draft.unit};
    }
    const source = requiredSource(draft.sourceId, datasets);
    return {source: {kind: "dataset", id: source.id}, distance, unit: draft.unit, dissolve: draft.dissolve};
  },
  acceptArtifact: (artifact, draft) => draft.bufferMode === "dataset"
    ? artifact.type === "FeatureCollection"
    : artifact.type === "Feature" && artifact.geometry?.type === "Polygon",
};
