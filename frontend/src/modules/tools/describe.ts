import type { ToolDefinition } from "../types.ts";
import { defaultDraft, requiredSource } from "./shared.ts";

export const describeTool: ToolDefinition = {
  id: "data.describe", title: "数据摘要", category: "数据", defaultDraft,
  buildInput: (draft, datasets) => ({dataset_id: requiredSource(draft.sourceId, datasets).id}),
  acceptArtifact: artifact => artifact.type === "DatasetSummary",
};
