import type { Position, Artifact, DatasetDescriptor } from "../types.ts";
import type { QueryForm } from "../lib/toolInputs.ts";
export type ToolId = string;
export type ToolDraft = {
  [key: string]: unknown;
  sourceId: string;
  maskId: string;
  point: Position | null;
  distance: string;
  unit: "km" | "m";
  bufferMode: "point" | "dataset";
  dissolve: boolean;
  query: QueryForm;
  prompt: string;
};
export type ToolDefinition = {
  id: string;
  title: string;
  category: string;
  defaultDraft: () => ToolDraft;
  buildInput: (draft: ToolDraft, datasets: DatasetDescriptor[]) => Record<string, unknown>;
  acceptArtifact: (artifact: Artifact, draft: ToolDraft) => boolean;
};
