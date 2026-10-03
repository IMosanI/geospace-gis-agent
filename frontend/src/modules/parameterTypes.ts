import type { DatasetDescriptor } from "../types.ts";
import type { ToolDraft } from "./types.ts";
export type ParameterProps = {
  draft: ToolDraft;
  datasets: DatasetDescriptor[];
  onPatch: (patch: Partial<ToolDraft>) => void;
  onPick: () => void;
};
