import { queryInput } from "../../lib/toolInputs.ts";
import type { ToolDefinition } from "../types.ts";
import { defaultDraft, requiredSource } from "./shared.ts";

export const queryTool: ToolDefinition = {
  id: "vector.query", title: "空间 / 属性查询", category: "矢量", defaultDraft,
  buildInput(draft, datasets) {
    const source = requiredSource(draft.sourceId, datasets);
    if (draft.query.field !== null && !source.fields.some(field => field.name === draft.query.field))
      throw new Error("查询字段已不在来源数据中，请重选字段。");
    return queryInput(source.id, draft.query);
  },
  acceptArtifact: artifact => artifact.type === "FeatureCollection",
};
